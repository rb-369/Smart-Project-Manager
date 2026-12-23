'use client';

import { useState, useEffect, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { api } from '@/lib/api';
import { readCache, writeCache } from '@/lib/cache';
import { useAuth } from '@/context/AuthContext';
import { HealthAnalyticsResponse, FeaturePriority } from '@/types';
import { Navbar } from '@/components/Navbar';
import { StaticLoader } from '@/components/StaticLoader';
import {
  Activity,
  AlertCircle,
  ArrowUpRight,
  CheckCircle2,
  Code,
  GitFork,
  Globe,
  RefreshCw,
  Star,
} from 'lucide-react';

const LANG_COLORS = [
  '#0047FF',
  '#10B981',
  '#F59E0B',
  '#8B5CF6',
  '#FF5533',
  '#06B6D4',
  '#EC4899',
  '#525252',
];

const PRIORITY_META: Record<FeaturePriority, { label: string; color: string; bg: string }> = {
  P0: { label: 'P0 Critical', color: '#FF5533', bg: 'bg-red-50 border-red-200 text-red-700' },
  P1: { label: 'P1 High', color: '#F59E0B', bg: 'bg-amber-50 border-amber-200 text-amber-800' },
  P2: { label: 'P2 Medium', color: '#10B981', bg: 'bg-emerald-50 border-emerald-200 text-emerald-800' },
  P3: { label: 'P3 Low', color: '#64748B', bg: 'bg-neutral-50 border-neutral-200 text-neutral-700' },
};

function getHealthBadge(score: number) {
  if (score >= 80) return { label: 'Healthy', cls: 'bg-emerald-50 text-emerald-800 border-emerald-200', bar: '#10B981' };
  if (score >= 55) return { label: 'Moderate', cls: 'bg-amber-50 text-amber-800 border-amber-200', bar: '#F59E0B' };
  return { label: 'Needs Attention', cls: 'bg-red-50 text-red-700 border-red-200', bar: '#FF5533' };
}

export default function HealthAnalyticsPage() {
  const router = useRouter();
  const { user, loading: authLoading, isAuthenticated } = useAuth();
  const [data, setData] = useState<HealthAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/login?next=/health');
    }
  }, [authLoading, isAuthenticated, router]);

  const fetchAnalytics = useCallback(async (isManualRefresh = false) => {
    if (!api.isAuthenticated()) return;
    const cacheKey = `devcommand_cache_health_${user?.id || 'default'}`;
    const cached = readCache<HealthAnalyticsResponse>(cacheKey);

    if (cached && !isManualRefresh) {
      setData(cached);
      setLoading(false);
    } else if (!cached) {
      setLoading(true);
    }

    if (isManualRefresh) setRefreshing(true);

    try {
      const res = await api.getProjectsHealthAnalytics();
      setData(res);
      setError(null);
      writeCache(cacheKey, res);
    } catch (err: any) {
      if (!cached) {
        setError(err?.message || 'Failed to load repository health analytics.');
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [user?.id]);

  useEffect(() => {
    if (isAuthenticated) {
      fetchAnalytics();
    }
  }, [isAuthenticated, fetchAnalytics]);

  // Compute SVG donut segments for language distribution
  const donutRadius = 42;
  const donutCircumference = 2 * Math.PI * donutRadius;
  let runningOffset = 0;
  const languageSegments = (data?.language_distribution || []).slice(0, 8).map((item, idx) => {
    const fraction = item.percentage / 100;
    const dash = Math.max(0, fraction * donutCircumference);
    const segment = {
      ...item,
      color: LANG_COLORS[idx % LANG_COLORS.length],
      dashArray: `${dash} ${donutCircumference - dash}`,
      dashOffset: -runningOffset,
    };
    runningOffset += dash;
    return segment;
  });

  const maxActivityTotal = Math.max(
    1,
    ...(data?.commit_activity || []).map((b) => b.total)
  );

  const totalOpenByPriority = Object.values(data?.open_issues_by_priority || {}).reduce(
    (sum, n) => sum + n,
    0
  );

  return (
    <div className="min-h-screen bg-[#F6F3EC] text-black flex flex-col font-sans selection:bg-[#DFFF4F] selection:text-black">
      <Navbar onSyncSuccess={() => fetchAnalytics(true)} />

      <main className="max-w-7xl mx-auto w-full px-4 sm:px-8 pt-6 pb-20 space-y-6 flex-1">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-3 border-b border-neutral-200/90">
          <div>
            <div className="flex items-center gap-2 mb-1">
              <span className="w-2 h-2 rounded-full bg-[#10B981] animate-pulse inline-block" />
              <span className="text-[11px] font-mono text-neutral-500 uppercase tracking-widest font-semibold">
                PORTFOLIO ANALYTICS &bull; REPOSITORY HEALTH
              </span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-black tracking-tight text-neutral-900 uppercase">
              Health &amp; Metrics Dashboard
            </h1>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => fetchAnalytics(true)}
              disabled={refreshing}
              className="px-3.5 py-2 rounded-xl bg-white hover:bg-neutral-50 border border-neutral-200/90 shadow-xs text-xs font-mono font-bold uppercase text-neutral-800 flex items-center gap-1.5 cursor-pointer transition disabled:opacity-60"
            >
              <RefreshCw className={`w-3.5 h-3.5 text-[#0047FF] ${refreshing ? 'animate-spin' : ''}`} />
              <span>{refreshing ? 'Refreshing...' : 'Refresh Metrics'}</span>
            </button>
            <Link
              href="/dashboard"
              className="px-3.5 py-2 rounded-xl bg-neutral-900 text-[#DFFF4F] hover:bg-[#0047FF] hover:text-white text-xs font-mono font-bold uppercase transition shadow-xs"
            >
              Mission Control
            </Link>
          </div>
        </div>

        {loading ? (
          <StaticLoader
            fullScreen={false}
            label="COMPUTING REPOSITORY HEALTH"
            sublabel="Aggregating activity timelines, language distribution, and open issues..."
          />
        ) : error || !data ? (
          <div className="bg-white border border-neutral-200/90 rounded-2xl p-12 text-center shadow-xs space-y-3">
            <AlertCircle className="w-8 h-8 text-[#FF5533] mx-auto" />
            <p className="text-sm font-mono font-bold text-neutral-800">
              {error || 'No analytics data available.'}
            </p>
            <button
              type="button"
              onClick={() => fetchAnalytics(true)}
              className="px-4 py-2 rounded-xl bg-[#DFFF4F] text-black text-xs font-mono font-bold uppercase border border-black cursor-pointer"
            >
              Retry
            </button>
          </div>
        ) : (
          <>
            {/* KPI Summary Row */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="bg-white border border-neutral-200/90 rounded-2xl p-5 shadow-xs space-y-2">
                <div className="flex items-center justify-between text-[11px] font-mono font-bold uppercase text-neutral-500">
                  <span>Avg Health Score</span>
                  <Activity className="w-4 h-4 text-[#10B981]" />
                </div>
                <div className="flex items-baseline gap-2">
                  <span className="text-4xl font-black num-tabular text-neutral-900">
                    {data.summary.avg_health_score}
                  </span>
                  <span className="text-xs font-mono text-neutral-500 font-bold">/ 100</span>
                </div>
                <div className="w-full h-2 bg-neutral-100 rounded-full overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all duration-700"
                    style={{
                      width: `${data.summary.avg_health_score}%`,
                      backgroundColor: getHealthBadge(data.summary.avg_health_score).bar,
                    }}
                  />
                </div>
              </div>

              <div className="bg-white border border-neutral-200/90 rounded-2xl p-5 shadow-xs space-y-2">
                <div className="flex items-center justify-between text-[11px] font-mono font-bold uppercase text-neutral-500">
                  <span>Stars &amp; Forks</span>
                  <Star className="w-4 h-4 text-amber-500" />
                </div>
                <div className="flex items-baseline gap-3">
                  <span className="text-4xl font-black num-tabular text-neutral-900">
                    {data.summary.total_stars}
                  </span>
                  <span className="inline-flex items-center gap-1 text-xs font-mono text-neutral-500 font-bold">
                    <GitFork className="w-3.5 h-3.5" />
                    {data.summary.total_forks} forks
                  </span>
                </div>
                <p className="text-[11px] font-mono text-neutral-500">
                  Across {data.summary.total_repositories} active repositories
                </p>
              </div>

              <div className="bg-white border border-neutral-200/90 rounded-2xl p-5 shadow-xs space-y-2">
                <div className="flex items-center justify-between text-[11px] font-mono font-bold uppercase text-neutral-500">
                  <span>Open Issues / Tasks</span>
                  <AlertCircle className="w-4 h-4 text-[#FF5533]" />
                </div>
                <div className="flex items-baseline gap-3">
                  <span className="text-4xl font-black num-tabular text-neutral-900">
                    {data.summary.open_issues}
                  </span>
                  <span className="text-xs font-mono text-emerald-700 font-bold">
                    {data.summary.completed_tasks} closed
                  </span>
                </div>
                <p className="text-[11px] font-mono text-neutral-500">
                  {data.open_issues_by_priority.P0 || 0} P0 critical items open
                </p>
              </div>

              <div className="bg-white border border-neutral-200/90 rounded-2xl p-5 shadow-xs space-y-2">
                <div className="flex items-center justify-between text-[11px] font-mono font-bold uppercase text-neutral-500">
                  <span>Active (Last 30d)</span>
                  <CheckCircle2 className="w-4 h-4 text-[#0047FF]" />
                </div>
                <div className="flex items-baseline gap-3">
                  <span className="text-4xl font-black num-tabular text-neutral-900">
                    {data.summary.active_last_30d}
                  </span>
                  <span className="text-xs font-mono text-amber-700 font-bold">
                    {data.summary.stale_over_90d} stale (90d+)
                  </span>
                </div>
                <p className="text-[11px] font-mono text-neutral-500">
                  {data.summary.total_repositories > 0
                    ? Math.round((data.summary.active_last_30d / data.summary.total_repositories) * 100)
                    : 0}
                  % of portfolio updated recently
                </p>
              </div>
            </div>

            {/* Charts Row: Commit Activity + Language Distribution */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              {/* 12-Week Commit & Delivery Activity Bar Chart */}
              <div className="lg:col-span-7 bg-white border border-neutral-200/90 rounded-2xl p-6 shadow-xs flex flex-col justify-between space-y-5">
                <div className="flex items-start justify-between gap-3 flex-wrap">
                  <div>
                    <h2 className="text-sm font-black uppercase tracking-tight text-neutral-900 flex items-center gap-2">
                      <Activity className="w-4 h-4 text-[#0047FF]" />
                      Commit &amp; Delivery Activity (12 Weeks)
                    </h2>
                    <p className="text-[11px] font-mono text-neutral-500 mt-0.5">
                      Weekly repo updates, newly logged tasks, and completed deliverables.
                    </p>
                  </div>
                  <div className="flex items-center gap-3 text-[10px] font-mono font-bold uppercase text-neutral-600">
                    <span className="flex items-center gap-1">
                      <span className="w-2.5 h-2.5 rounded-xs bg-[#0047FF]" /> Updates
                    </span>
                    <span className="flex items-center gap-1">
                      <span className="w-2.5 h-2.5 rounded-xs bg-amber-400" /> Created
                    </span>
                    <span className="flex items-center gap-1">
                      <span className="w-2.5 h-2.5 rounded-xs bg-[#10B981]" /> Closed
                    </span>
                  </div>
                </div>

                <div className="h-56 flex items-end gap-2 sm:gap-3 pt-4 border-b border-neutral-200 pb-2">
                  {data.commit_activity.map((bucket) => {
                    const updatesH = (bucket.updates / maxActivityTotal) * 100;
                    const createdH = (bucket.tasks_created / maxActivityTotal) * 100;
                    const closedH = (bucket.tasks_completed / maxActivityTotal) * 100;
                    return (
                      <div
                        key={bucket.label}
                        className="flex-1 h-full flex flex-col justify-end items-center group relative"
                        title={`${bucket.label}: ${bucket.updates} updates, ${bucket.tasks_created} created, ${bucket.tasks_completed} closed`}
                      >
                        <div className="w-full max-w-8 flex flex-col justify-end rounded-t-md overflow-hidden bg-neutral-100 h-full">
                          {bucket.total > 0 && (
                            <div className="w-full flex flex-col justify-end h-full">
                              {closedH > 0 && (
                                <div
                                  className="w-full bg-[#10B981] transition-all duration-500"
                                  style={{ height: `${Math.max(createdH + updatesH + closedH > 0 ? closedH : 0, 6)}%` }}
                                />
                              )}
                              {createdH > 0 && (
                                <div
                                  className="w-full bg-amber-400 transition-all duration-500"
                                  style={{ height: `${Math.max(createdH, 6)}%` }}
                                />
                              )}
                              {updatesH > 0 && (
                                <div
                                  className="w-full bg-[#0047FF] transition-all duration-500"
                                  style={{ height: `${Math.max(updatesH, 6)}%` }}
                                />
                              )}
                            </div>
                          )}
                        </div>
                        <span className="text-[9px] font-mono text-neutral-500 mt-1.5 whitespace-nowrap hidden sm:block">
                          {bucket.label}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Language Distribution Donut Chart */}
              <div className="lg:col-span-5 bg-white border border-neutral-200/90 rounded-2xl p-6 shadow-xs space-y-5">
                <div>
                  <h2 className="text-sm font-black uppercase tracking-tight text-neutral-900 flex items-center gap-2">
                    <Code className="w-4 h-4 text-[#0047FF]" />
                    Language Distribution
                  </h2>
                  <p className="text-[11px] font-mono text-neutral-500 mt-0.5">
                    Share of repositories and stars by primary language.
                  </p>
                </div>

                {languageSegments.length === 0 ? (
                  <p className="text-xs font-mono text-neutral-500 py-12 text-center">
                    No language metadata available yet.
                  </p>
                ) : (
                  <div className="flex flex-col sm:flex-row items-center gap-6">
                    <div className="relative w-36 h-36 shrink-0">
                      <svg viewBox="0 0 110 110" className="w-full h-full -rotate-90">
                        <circle
                          cx="55"
                          cy="55"
                          r={donutRadius}
                          fill="transparent"
                          stroke="#F3F4F6"
                          strokeWidth="16"
                        />
                        {languageSegments.map((seg) => (
                          <circle
                            key={seg.language}
                            cx="55"
                            cy="55"
                            r={donutRadius}
                            fill="transparent"
                            stroke={seg.color}
                            strokeWidth="16"
                            strokeDasharray={seg.dashArray}
                            strokeDashoffset={seg.dashOffset}
                            className="transition-all duration-700"
                          />
                        ))}
                      </svg>
                      <div className="absolute inset-0 flex flex-col items-center justify-center">
                        <span className="text-xl font-black text-neutral-900 font-mono num-tabular">
                          {data.language_distribution.length}
                        </span>
                        <span className="text-[9px] font-mono text-neutral-500 uppercase font-bold">
                          Langs
                        </span>
                      </div>
                    </div>

                    <div className="flex-1 w-full space-y-2 max-h-44 overflow-y-auto pr-1">
                      {languageSegments.map((seg) => (
                        <div key={seg.language} className="flex items-center justify-between text-xs font-mono gap-2">
                          <div className="flex items-center gap-2 min-w-0">
                            <span
                              className="w-2.5 h-2.5 rounded-full shrink-0"
                              style={{ backgroundColor: seg.color }}
                            />
                            <span className="font-bold text-neutral-900 truncate">{seg.language}</span>
                          </div>
                          <div className="flex items-center gap-2 shrink-0 text-[11px] text-neutral-600">
                            <span>{seg.count} repos</span>
                            <span className="font-bold text-neutral-900 w-11 text-right">{seg.percentage}%</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Open Issues Priority & Status Breakdown */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
              <div className="bg-white border border-neutral-200/90 rounded-2xl p-6 shadow-xs space-y-4">
                <div>
                  <h2 className="text-sm font-black uppercase tracking-tight text-neutral-900 flex items-center gap-2">
                    <AlertCircle className="w-4 h-4 text-[#FF5533]" />
                    Open Issues by Priority
                  </h2>
                  <p className="text-[11px] font-mono text-neutral-500 mt-0.5">
                    Uncompleted backlog and in-progress tasks across managed repositories.
                  </p>
                </div>

                <div className="space-y-3">
                  {(['P0', 'P1', 'P2', 'P3'] as FeaturePriority[]).map((prio) => {
                    const count = data.open_issues_by_priority[prio] || 0;
                    const pct = totalOpenByPriority > 0 ? Math.round((count / totalOpenByPriority) * 100) : 0;
                    const meta = PRIORITY_META[prio];
                    return (
                      <div key={prio} className="space-y-1">
                        <div className="flex items-center justify-between text-xs font-mono">
                          <span className={`px-2 py-0.5 rounded-md border text-[10px] font-bold uppercase ${meta.bg}`}>
                            {meta.label}
                          </span>
                          <span className="font-bold text-neutral-800">
                            {count} <span className="text-neutral-400 font-normal">({pct}%)</span>
                          </span>
                        </div>
                        <div className="w-full h-2.5 bg-neutral-100 rounded-full overflow-hidden">
                          <div
                            className="h-full rounded-full transition-all duration-700"
                            style={{ width: `${pct}%`, backgroundColor: meta.color }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="bg-white border border-neutral-200/90 rounded-2xl p-6 shadow-xs space-y-4">
                <div>
                  <h2 className="text-sm font-black uppercase tracking-tight text-neutral-900">
                    Repository Lifecycle Breakdown
                  </h2>
                  <p className="text-[11px] font-mono text-neutral-500 mt-0.5">
                    Distribution of active repositories by current status.
                  </p>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  {Object.entries(data.status_breakdown).length === 0 ? (
                    <p className="text-xs font-mono text-neutral-500 col-span-full">No status data yet.</p>
                  ) : (
                    Object.entries(data.status_breakdown).map(([statusKey, count]) => (
                      <div
                        key={statusKey}
                        className="p-3.5 rounded-xl bg-neutral-50 border border-neutral-200/80 space-y-1"
                      >
                        <div className="text-[10px] font-mono font-bold uppercase text-neutral-500">
                          {statusKey.replace('_', ' ')}
                        </div>
                        <div className="text-2xl font-black num-tabular text-neutral-900">{count}</div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>

            {/* Repository Health Matrix Table */}
            <div className="bg-white border border-neutral-200/90 rounded-2xl shadow-xs overflow-hidden">
              <div className="p-6 pb-4 border-b border-neutral-100 flex items-center justify-between flex-wrap gap-2">
                <div>
                  <h2 className="text-sm font-black uppercase tracking-tight text-neutral-900">
                    Repository Health Matrix
                  </h2>
                  <p className="text-[11px] font-mono text-neutral-500 mt-0.5">
                    Composite score from update recency (40%), task velocity (35%), docs (15%), and live URL (10%).
                  </p>
                </div>
                <span className="text-[11px] font-mono font-bold text-neutral-600 bg-neutral-100 px-2.5 py-1 rounded-lg">
                  {data.repositories.length} repos
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs font-mono">
                  <thead>
                    <tr className="bg-neutral-50 text-[10px] font-bold uppercase text-neutral-500 border-b border-neutral-200">
                      <th className="py-3 px-4">Repository</th>
                      <th className="py-3 px-4">Language</th>
                      <th className="py-3 px-4">Health</th>
                      <th className="py-3 px-4 text-right">Stars</th>
                      <th className="py-3 px-4 text-right">Open Issues</th>
                      <th className="py-3 px-4 text-right">Updated</th>
                      <th className="py-3 px-4">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100">
                    {data.repositories.map((repo) => {
                      const badge = getHealthBadge(repo.health_score);
                      return (
                        <tr key={repo.id} className="hover:bg-neutral-50/80 transition-colors">
                          <td className="py-3 px-4">
                            <Link
                              href={`/projects/${repo.id}`}
                              className="font-bold text-neutral-900 hover:text-[#0047FF] inline-flex items-center gap-1"
                            >
                              <span>{repo.name}</span>
                              {repo.has_live_url && (
                                <Globe className="w-3 h-3 text-emerald-600" aria-label="Live URL deployed" />
                              )}
                              <ArrowUpRight className="w-3 h-3 opacity-50" />
                            </Link>
                          </td>
                          <td className="py-3 px-4 text-neutral-700">{repo.primary_language}</td>
                          <td className="py-3 px-4">
                            <div className="flex items-center gap-2 min-w-32">
                              <div className="w-20 h-2 bg-neutral-100 rounded-full overflow-hidden">
                                <div
                                  className="h-full rounded-full"
                                  style={{ width: `${repo.health_score}%`, backgroundColor: badge.bar }}
                                />
                              </div>
                              <span className="font-bold text-neutral-900 w-7">{repo.health_score}</span>
                            </div>
                          </td>
                          <td className="py-3 px-4 text-right num-tabular text-neutral-800">
                            {repo.stars_count}
                          </td>
                          <td className="py-3 px-4 text-right num-tabular">
                            <span className={repo.open_issues > 0 ? 'font-bold text-[#FF5533]' : 'text-neutral-500'}>
                              {repo.open_issues}
                            </span>
                          </td>
                          <td className="py-3 px-4 text-right text-neutral-600">
                            {repo.days_since_update === 0 ? 'Today' : `${repo.days_since_update}d ago`}
                          </td>
                          <td className="py-3 px-4">
                            <span className={`px-2 py-0.5 rounded-full border text-[10px] font-bold uppercase whitespace-nowrap ${badge.cls}`}>
                              {badge.label}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
