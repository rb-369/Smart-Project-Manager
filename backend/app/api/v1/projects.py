import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session, select, func, or_

from app.core.database import get_session
from app.models.user import User
from app.models.project import Project
from app.models.feature import Feature
from app.models.enums import ProjectType, ProjectStatus, FeatureStatus, FeaturePriority
from app.schemas.project import (
    CreateProjectRequest,
    UpdateProjectRequest,
    ConfirmTriageRequest,
    BatchReorderRequest,
    ProjectSummaryResponse,
    ProjectDetailResponse,
)
from app.schemas.feature import FeatureResponse
from app.api.deps import get_current_user

router = APIRouter(prefix="/projects", tags=["Projects"])

PRIORITY_WEIGHTS = {
    FeaturePriority.P0: 4,
    FeaturePriority.P1: 3,
    FeaturePriority.P2: 2,
    FeaturePriority.P3: 1,
}


def calculate_project_progress(project: Project, features: List[Feature]) -> int:
    """Calculate priority-weighted progress percentage or return manual override."""
    if project.use_manual_progress and project.manual_progress_override is not None:
        return min(max(project.manual_progress_override, 0), 100)

    if not features:
        return 0

    total_weight = sum(PRIORITY_WEIGHTS.get(f.priority, 1) for f in features)
    if total_weight == 0:
        return 0

    done_weight = sum(
        PRIORITY_WEIGHTS.get(f.priority, 1)
        for f in features
        if f.status == FeatureStatus.DONE
    )
    return round((done_weight / total_weight) * 100)


def _to_project_summary(project: Project, features: List[Feature]) -> ProjectSummaryResponse:
    done_count = sum(1 for f in features if f.status == FeatureStatus.DONE)
    progress = calculate_project_progress(project, features)
    return ProjectSummaryResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        html_url=project.html_url,
        live_url=project.live_url,
        primary_language=project.primary_language,
        github_repo_id=project.github_repo_id,
        project_type=project.project_type,
        status=project.status,
        goal=project.goal,
        needs_review=project.needs_review,
        is_starred=bool(project.is_starred),
        is_hidden=bool(project.is_hidden),
        order_index=int(project.order_index or 0),
        progress_percentage=progress,
        total_features=len(features),
        completed_features=done_count,
        stars_count=project.stars_count,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


@router.get("", response_model=List[ProjectSummaryResponse])
def list_projects(
    status_filter: Optional[ProjectStatus] = Query(None, alias="status"),
    type_filter: Optional[ProjectType] = Query(None, alias="project_type"),
    needs_review: Optional[bool] = Query(None),
    is_starred: Optional[bool] = Query(None),
    is_hidden: Optional[bool] = Query(None, description="Filter hidden projects (None = all non-hidden)"),
    has_live_url: Optional[bool] = Query(None),
    language: Optional[str] = Query(None, description="Filter by programming language (comma-separated supported)"),
    min_stars: Optional[int] = Query(None, ge=0, description="Minimum GitHub star count"),
    updated_within_days: Optional[int] = Query(None, ge=1, description="Only projects updated within the last N days"),
    stale_days: Optional[int] = Query(None, ge=1, description="Only projects not updated in the last N days"),
    sort_by: Optional[str] = Query(None, description="Sort order: default, stars, progress, recent, name, order"),
    search: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """List all projects belonging to the user with dynamic progress, feature counts, and advanced filtering."""
    query = select(Project).where(Project.user_id == current_user.id)

    if status_filter:
        query = query.where(Project.status == status_filter)
    if type_filter:
        query = query.where(Project.project_type == type_filter)
    if needs_review is not None:
        query = query.where(Project.needs_review == needs_review)
    if is_starred is not None:
        query = query.where(Project.is_starred == is_starred)
    if is_hidden is not None:
        query = query.where(Project.is_hidden == is_hidden)
    if has_live_url is True:
        query = query.where(Project.live_url.is_not(None))
    if language:
        langs = [l.strip().lower() for l in language.split(",") if l.strip()]
        if langs:
            query = query.where(func.lower(Project.primary_language).in_(langs))
    if min_stars is not None:
        query = query.where(Project.stars_count >= min_stars)
    if updated_within_days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=updated_within_days)
        query = query.where(Project.updated_at >= cutoff)
    if stale_days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=stale_days)
        query = query.where(Project.updated_at < cutoff)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                Project.name.ilike(term),
                Project.description.ilike(term),
                Project.primary_language.ilike(term),
                Project.live_url.ilike(term),
            )
        )

    sort_key = (sort_by or "default").lower()
    if sort_key == "stars":
        query = query.order_by(Project.stars_count.desc(), Project.updated_at.desc())
    elif sort_key == "recent":
        query = query.order_by(Project.updated_at.desc())
    elif sort_key == "name":
        query = query.order_by(Project.name.asc())
    elif sort_key == "order":
        query = query.order_by(Project.order_index.asc(), Project.updated_at.desc())
    else:
        query = query.order_by(
            Project.is_starred.desc(),
            Project.order_index.asc(),
            Project.updated_at.desc(),
        )
    projects = session.exec(query).all()

    # Batch-fetch all features in one query to avoid N+1 database round-trips
    project_ids = [p.id for p in projects]
    features_by_project: dict = {}
    if project_ids:
        all_features = session.exec(
            select(Feature).where(Feature.project_id.in_(project_ids))
        ).all()
        for f in all_features:
            features_by_project.setdefault(f.project_id, []).append(f)

    results = [_to_project_summary(p, features_by_project.get(p.id, [])) for p in projects]
    if sort_key == "progress":
        results.sort(key=lambda item: item.progress_percentage, reverse=True)
    return results


@router.patch("/reorder", response_model=List[ProjectSummaryResponse])
def reorder_projects(
    request: BatchReorderRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Batch updates custom order_index for projects (drag-and-drop or manual reordering)."""
    updated_projects = []
    for item in request.items:
        p = session.exec(
            select(Project).where(Project.id == item.id, Project.user_id == current_user.id)
        ).first()
        if p:
            p.order_index = item.order_index
            session.add(p)
            updated_projects.append(p)
    session.commit()

    for p in updated_projects:
        try:
            from app.services.mongodb_sync import MongoDBSyncService
            MongoDBSyncService.sync_project(p)
        except Exception:
            pass

    query = (
        select(Project)
        .where(Project.user_id == current_user.id)
        .order_by(Project.is_starred.desc(), Project.order_index.asc(), Project.updated_at.desc())
    )
    all_p = session.exec(query).all()
    project_ids = [p.id for p in all_p]
    features_by_project: dict = {}
    if project_ids:
        all_features = session.exec(
            select(Feature).where(Feature.project_id.in_(project_ids))
        ).all()
        for f in all_features:
            features_by_project.setdefault(f.project_id, []).append(f)
    return [_to_project_summary(p, features_by_project.get(p.id, [])) for p in all_p]


@router.post("", response_model=ProjectSummaryResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    request: CreateProjectRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Create a new manual project."""
    project = Project(
        user_id=current_user.id,
        name=request.name.strip(),
        description=request.description,
        project_type=request.project_type,
        status=request.status,
        goal=request.goal,
        primary_language=request.primary_language,
        html_url=request.html_url,
        live_url=request.live_url,
        is_starred=request.is_starred,
        is_hidden=request.is_hidden,
        order_index=request.order_index,
        needs_review=False,
    )
    session.add(project)
    session.commit()
    session.refresh(project)

    try:
        from app.services.mongodb_sync import MongoDBSyncService
        MongoDBSyncService.sync_project(project)
    except Exception:
        pass

    return _to_project_summary(project, [])


@router.get("/analytics/health")
def get_projects_health_analytics(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Return portfolio-wide repository health analytics: activity, languages, open issues, and per-repo scores."""
    projects = session.exec(
        select(Project).where(
            Project.user_id == current_user.id,
            Project.is_hidden == False,  # noqa: E712
        )
    ).all()

    project_ids = [p.id for p in projects]
    features_by_project: dict = {}
    all_features: List[Feature] = []
    if project_ids:
        all_features = session.exec(
            select(Feature).where(Feature.project_id.in_(project_ids))
        ).all()
        for f in all_features:
            features_by_project.setdefault(f.project_id, []).append(f)

    now = datetime.now(timezone.utc)

    def _aware(dt: Optional[datetime]) -> datetime:
        if dt is None:
            return now
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)

    # 1. Language distribution
    lang_map: dict = {}
    for p in projects:
        lang = (p.primary_language or "Other").strip() or "Other"
        entry = lang_map.setdefault(lang, {"language": lang, "count": 0, "stars": 0})
        entry["count"] += 1
        entry["stars"] += int(p.stars_count or 0)

    total_projects = len(projects)
    language_distribution = sorted(
        [
            {
                **entry,
                "percentage": round((entry["count"] / total_projects) * 100, 1) if total_projects else 0.0,
            }
            for entry in lang_map.values()
        ],
        key=lambda x: (-x["count"], -x["stars"], x["language"]),
    )

    # 2. Rolling 12-week commit / delivery activity (based on project updates, task creations, and completions)
    activity_buckets = []
    for weeks_ago in range(11, -1, -1):
        week_end = now - timedelta(days=weeks_ago * 7)
        week_start = week_end - timedelta(days=7)
        label = week_end.strftime("%b %d")
        activity_buckets.append({
            "label": label,
            "start": week_start,
            "end": week_end,
            "updates": 0,
            "tasks_completed": 0,
            "tasks_created": 0,
        })

    for p in projects:
        u_dt = _aware(p.updated_at)
        for b in activity_buckets:
            if b["start"] <= u_dt < b["end"]:
                b["updates"] += 1
                break

    for f in all_features:
        c_dt = _aware(f.created_at)
        for b in activity_buckets:
            if b["start"] <= c_dt < b["end"]:
                b["tasks_created"] += 1
                break
        if f.completed_at:
            d_dt = _aware(f.completed_at)
            for b in activity_buckets:
                if b["start"] <= d_dt < b["end"]:
                    b["tasks_completed"] += 1
                    break

    commit_activity = [
        {
            "label": b["label"],
            "updates": b["updates"],
            "tasks_created": b["tasks_created"],
            "tasks_completed": b["tasks_completed"],
            "total": b["updates"] + b["tasks_created"] + b["tasks_completed"],
        }
        for b in activity_buckets
    ]

    # 3. Open issues / backlog priority breakdown & status breakdown
    open_by_priority = {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
    open_issues_total = 0
    completed_tasks_total = 0
    for f in all_features:
        if f.status == FeatureStatus.DONE:
            completed_tasks_total += 1
        else:
            open_issues_total += 1
            prio_key = f.priority.value if hasattr(f.priority, "value") else str(f.priority)
            if prio_key in open_by_priority:
                open_by_priority[prio_key] += 1

    status_counts: dict = {}
    for p in projects:
        s_key = p.status.value if hasattr(p.status, "value") else str(p.status)
        status_counts[s_key] = status_counts.get(s_key, 0) + 1

    # 4. Per-repo health scores & summary stats
    total_stars = sum(int(p.stars_count or 0) for p in projects)
    total_forks = sum(int(p.forks_count or 0) for p in projects)
    active_last_30d = 0
    stale_over_90d = 0
    repo_health_list = []

    for p in projects:
        p_features = features_by_project.get(p.id, [])
        progress = calculate_project_progress(p, p_features)
        open_count = sum(1 for f in p_features if f.status != FeatureStatus.DONE)
        age_days = max(0, (now - _aware(p.updated_at)).days)
        if age_days <= 30:
            active_last_30d += 1
        if age_days > 90:
            stale_over_90d += 1

        # Composite health score (0–100): recency (40) + progress (35) + docs/README (15) + live URL (10)
        recency_score = 40 if age_days <= 7 else 30 if age_days <= 30 else 18 if age_days <= 90 else 5
        progress_score = round((progress / 100) * 35)
        docs_score = 15 if (p.readme_content or p.description) else 0
        live_score = 10 if p.live_url else 0
        health_score = min(100, recency_score + progress_score + docs_score + live_score)

        repo_health_list.append({
            "id": str(p.id),
            "name": p.name,
            "primary_language": p.primary_language or "Other",
            "status": p.status.value if hasattr(p.status, "value") else str(p.status),
            "stars_count": int(p.stars_count or 0),
            "forks_count": int(p.forks_count or 0),
            "open_issues": open_count,
            "total_features": len(p_features),
            "progress_percentage": progress,
            "health_score": health_score,
            "days_since_update": age_days,
            "has_live_url": bool(p.live_url),
            "updated_at": _aware(p.updated_at).isoformat(),
        })

    repo_health_list.sort(key=lambda r: (r["health_score"], r["stars_count"]), reverse=True)
    avg_health = (
        round(sum(r["health_score"] for r in repo_health_list) / len(repo_health_list))
        if repo_health_list
        else 0
    )

    return {
        "summary": {
            "total_repositories": total_projects,
            "avg_health_score": avg_health,
            "total_stars": total_stars,
            "total_forks": total_forks,
            "open_issues": open_issues_total,
            "completed_tasks": completed_tasks_total,
            "active_last_30d": active_last_30d,
            "stale_over_90d": stale_over_90d,
        },
        "commit_activity": commit_activity,
        "language_distribution": language_distribution,
        "open_issues_by_priority": open_by_priority,
        "status_breakdown": status_counts,
        "repositories": repo_health_list,
    }


@router.get("/{project_id}", response_model=ProjectDetailResponse)
def get_project_detail(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Retrieve full project details with complete features list."""
    stmt = select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    project = session.exec(stmt).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    feat_stmt = (
        select(Feature)
        .where(Feature.project_id == project.id)
        .order_by(Feature.order_index.asc(), Feature.created_at.asc())
    )
    features = session.exec(feat_stmt).all()
    summary = _to_project_summary(project, features)

    return ProjectDetailResponse(
        **summary.model_dump(),
        features=[FeatureResponse.model_validate(f) for f in features],
        use_manual_progress=project.use_manual_progress,
        manual_progress_override=project.manual_progress_override,
        readme_content=project.readme_content,
    )


@router.patch("/{project_id}", response_model=ProjectSummaryResponse)
def update_project(
    project_id: uuid.UUID,
    request: UpdateProjectRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Update project metadata, status, goal, or manual progress."""
    stmt = select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    project = session.exec(stmt).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    if request.name is not None:
        project.name = request.name.strip()
    if request.description is not None:
        project.description = request.description
    if request.project_type is not None:
        project.project_type = request.project_type
    if request.status is not None:
        project.status = request.status
    if request.goal is not None:
        project.goal = request.goal
    if request.primary_language is not None:
        project.primary_language = request.primary_language
    if request.html_url is not None:
        project.html_url = request.html_url
    if request.live_url is not None:
        project.live_url = request.live_url.strip() if request.live_url.strip() else None
    if request.is_starred is not None:
        project.is_starred = request.is_starred
    if request.is_hidden is not None:
        project.is_hidden = request.is_hidden
    if request.order_index is not None:
        project.order_index = request.order_index
    if request.use_manual_progress is not None:
        project.use_manual_progress = request.use_manual_progress
    if request.manual_progress_override is not None:
        project.manual_progress_override = request.manual_progress_override

    project.updated_at = datetime.now(timezone.utc)
    session.add(project)
    session.commit()
    session.refresh(project)

    try:
        from app.services.mongodb_sync import MongoDBSyncService
        MongoDBSyncService.sync_project(project)
    except Exception:
        pass

    features = session.exec(select(Feature).where(Feature.project_id == project.id)).all()
    return _to_project_summary(project, features)


@router.patch("/{project_id}/star", response_model=ProjectSummaryResponse)
def toggle_star_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Toggle starred / main status for a project."""
    stmt = select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    project = session.exec(stmt).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    project.is_starred = not project.is_starred
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)
    session.commit()
    session.refresh(project)

    try:
        from app.services.mongodb_sync import MongoDBSyncService
        MongoDBSyncService.sync_project(project)
    except Exception:
        pass

    features = session.exec(select(Feature).where(Feature.project_id == project.id)).all()
    return _to_project_summary(project, features)


@router.patch("/{project_id}/hide", response_model=ProjectSummaryResponse)
def toggle_hide_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Toggle hidden / soft-deleted status for a project."""
    stmt = select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    project = session.exec(stmt).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    project.is_hidden = not project.is_hidden
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)
    session.commit()
    session.refresh(project)

    try:
        from app.services.mongodb_sync import MongoDBSyncService
        MongoDBSyncService.sync_project(project)
    except Exception:
        pass

    features = session.exec(select(Feature).where(Feature.project_id == project.id)).all()
    return _to_project_summary(project, features)


@router.post("/{project_id}/confirm-triage", response_model=ProjectSummaryResponse)
def confirm_triage(
    project_id: uuid.UUID,
    request: ConfirmTriageRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Confirm AI-triage suggestions: sets project type & goal, adds initial features, clears needs_review."""
    stmt = select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    project = session.exec(stmt).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    project.project_type = request.project_type
    project.goal = request.goal
    project.needs_review = False
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)

    # Insert initial features if provided
    created_features: List[Feature] = []
    if request.initial_features:
        for idx, f in enumerate(request.initial_features):
            prio = f.get("priority", "P1")
            if prio not in FeaturePriority.__members__:
                prio = "P1"
            feature = Feature(
                project_id=project.id,
                title=f.get("title", f"Feature {idx + 1}"),
                description=f.get("description"),
                priority=FeaturePriority(prio),
                status=FeatureStatus.BACKLOG,
                order_index=idx,
            )
            session.add(feature)
            created_features.append(feature)

    session.commit()
    session.refresh(project)

    try:
        from app.services.mongodb_sync import MongoDBSyncService
        MongoDBSyncService.sync_project(project)
        for cf in created_features:
            session.refresh(cf)
            MongoDBSyncService.sync_feature(cf)
    except Exception:
        pass

    features = session.exec(select(Feature).where(Feature.project_id == project.id)).all()
    return _to_project_summary(project, features)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Delete a project and cascade delete all its features."""
    stmt = select(Project).where(Project.id == project_id, Project.user_id == current_user.id)
    project = session.exec(stmt).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    session.delete(project)
    session.commit()

    try:
        from app.services.mongodb_sync import MongoDBSyncService
        MongoDBSyncService.delete_project(project_id)
    except Exception:
        pass

