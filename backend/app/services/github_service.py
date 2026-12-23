import asyncio
import base64
import threading
from typing import Dict, List, Optional, Tuple
import httpx
from sqlmodel import Session, select

from app.core.security import decrypt_token
from app.models.user import User
from app.models.project import Project
from app.models.enums import ProjectType, ProjectStatus


class GitHubService:
    BASE_URL = "https://api.github.com"
    HEADERS = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "DevCommand-App",
    }

    @classmethod
    async def fetch_user_repositories(cls, token: str) -> List[dict]:
        """Fetch all repositories belonging to the authenticated user."""
        headers = {**cls.HEADERS, "Authorization": f"Bearer {token}"}
        url = f"{cls.BASE_URL}/user/repos?sort=created&direction=desc&per_page=100&affiliation=owner"
        
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 401:
                raise ValueError("Invalid or expired GitHub Personal Access Token")
            if resp.status_code != 200:
                raise RuntimeError(f"GitHub API returned error: {resp.status_code} - {resp.text}")
            return resp.json()

    @classmethod
    async def fetch_repo_readme(
        cls,
        token: str,
        full_name: str,
        client: Optional[httpx.AsyncClient] = None,
    ) -> Optional[str]:
        """Fetch raw README content for a repository to supply AI triage context."""
        headers = {**cls.HEADERS, "Authorization": f"Bearer {token}"}
        url = f"{cls.BASE_URL}/repos/{full_name}/readme"

        try:
            if client is not None:
                resp = await client.get(url, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=10.0) as tmp_client:
                    resp = await tmp_client.get(url, headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                content = data.get("content", "")
                encoding = data.get("encoding", "")
                if encoding == "base64" and content:
                    decoded = base64.b64decode(content).decode("utf-8", errors="ignore")
                    # Truncate large READMEs to 4,000 chars to fit easily into AI context
                    return decoded[:4000]
        except Exception:
            pass
        return None

    @classmethod
    async def sync_repositories(cls, user: User, session: Session) -> Tuple[int, int, List[str]]:
        """Sync user repositories from GitHub into Projects table.
        
        Returns: (new_repos_count, updated_repos_count, imported_repo_names)
        """
        if not user.encrypted_github_token:
            raise ValueError("No GitHub token connected. Please set your GitHub PAT in settings.")

        token = decrypt_token(user.encrypted_github_token)
        if not token:
            raise ValueError("Failed to decrypt GitHub token.")

        repos = await cls.fetch_user_repositories(token)

        # Query existing project repo IDs for this user
        existing_stmt = select(Project).where(
            Project.user_id == user.id,
            Project.github_repo_id.is_not(None)
        )
        existing_projects = session.exec(existing_stmt).all()
        existing_by_repo_id = {p.github_repo_id: p for p in existing_projects}

        new_count = 0
        updated_count = 0
        newly_imported_names: List[str] = []
        changed_projects: List[Project] = []

        # Collect new repos first so we can fetch their READMEs concurrently
        new_repo_payloads: List[dict] = []
        for r in repos:
            repo_id = r.get("id")
            if not repo_id:
                continue

            repo_name = r.get("name", "Untitled")
            full_name = r.get("full_name", repo_name)
            desc = r.get("description")
            html_url = r.get("html_url")
            lang = r.get("language")
            stars = r.get("stargazers_count", 0)
            forks = r.get("forks_count", 0)
            default_branch = r.get("default_branch", "main")

            homepage = r.get("homepage")
            if homepage and not str(homepage).startswith("http"):
                homepage = f"https://{homepage}" if homepage.strip() else None

            if repo_id in existing_by_repo_id:
                # Update existing repo stats (preserving is_hidden, is_starred, order_index)
                existing_p = existing_by_repo_id[repo_id]
                dirty = (
                    existing_p.stars_count != stars
                    or existing_p.forks_count != forks
                    or (desc and not existing_p.description)
                    or (html_url and existing_p.html_url != html_url)
                    or (lang and not existing_p.primary_language)
                    or (homepage and not existing_p.live_url)
                )
                existing_p.stars_count = stars
                existing_p.forks_count = forks
                if desc and not existing_p.description:
                    existing_p.description = desc
                if html_url:
                    existing_p.html_url = html_url
                if lang and not existing_p.primary_language:
                    existing_p.primary_language = lang
                if homepage and not existing_p.live_url:
                    existing_p.live_url = homepage
                if dirty:
                    session.add(existing_p)
                    changed_projects.append(existing_p)
                updated_count += 1
            else:
                new_repo_payloads.append({
                    "repo_id": repo_id,
                    "repo_name": repo_name,
                    "full_name": full_name,
                    "desc": desc,
                    "html_url": html_url,
                    "lang": lang,
                    "stars": stars,
                    "forks": forks,
                    "default_branch": default_branch,
                    "homepage": homepage,
                })

        # Fetch READMEs concurrently with a shared HTTP client and bounded concurrency
        readmes: Dict[int, Optional[str]] = {}
        if new_repo_payloads:
            sem = asyncio.Semaphore(5)

            async def _fetch_one(client: httpx.AsyncClient, item: dict) -> Tuple[int, Optional[str]]:
                async with sem:
                    content = await cls.fetch_repo_readme(token, item["full_name"], client=client)
                    return item["repo_id"], content

            async with httpx.AsyncClient(timeout=10.0) as client:
                results = await asyncio.gather(
                    *(_fetch_one(client, item) for item in new_repo_payloads),
                    return_exceptions=False,
                )
                readmes = dict(results)

        for item in new_repo_payloads:
            homepage = item["homepage"]
            new_project = Project(
                user_id=user.id,
                github_repo_id=item["repo_id"],
                name=item["repo_name"],
                description=item["desc"],
                html_url=item["html_url"],
                live_url=homepage,
                primary_language=item["lang"],
                stars_count=item["stars"],
                forks_count=item["forks"],
                default_branch=item["default_branch"],
                readme_content=readmes.get(item["repo_id"]),
                project_type=ProjectType.PRODUCTION if (homepage and any(k in str(homepage).lower() for k in ["vercel.app", "render.com", "netlify.app"])) else ProjectType.RESUME,
                status=ProjectStatus.IN_PROGRESS,
                needs_review=True,  # Put in Needs Review Tray
                is_starred=False,
                is_hidden=False,
                order_index=0,
            )
            session.add(new_project)
            changed_projects.append(new_project)
            new_count += 1
            newly_imported_names.append(item["repo_name"])

        session.commit()

        # Mirror only changed/new projects to MongoDB Atlas + RAG in the background
        if changed_projects:
            projects_snapshot = list(changed_projects)
            for p in projects_snapshot:
                session.refresh(p)

            def _sync_bg(items: List[Project]) -> None:
                try:
                    from app.services.mongodb_sync import MongoDBSyncService
                    for proj in items:
                        MongoDBSyncService.sync_project(proj)
                except Exception:
                    pass

            threading.Thread(target=_sync_bg, args=(projects_snapshot,), daemon=True).start()

        return new_count, updated_count, newly_imported_names
