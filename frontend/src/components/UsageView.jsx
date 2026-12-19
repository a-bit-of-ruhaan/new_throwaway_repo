import React, { useMemo, useState } from 'react';
import { friendlyOutcomeLabel, shortDateLabel, statusBadgeClass } from '../utils/uiHelpers';

export default function UsageView({ th, health, statusData, runs }) {
  const [chartMode, setChartMode] = useState('tokens'); // 'tokens' | 'runs'
  const [hoveredDay, setHoveredDay] = useState(null);

  const tokensUsed = statusData?.tokens_spent ?? 0;
  const maxTokens = statusData?.max_tokens ?? health?.budgets?.max_tokens ?? 150000;
  const prsUsed = statusData?.prs_opened ?? 0;
  const maxPrs = statusData?.max_prs ?? health?.budgets?.max_prs ?? 3;
  const reposCreated = statusData?.repos_created ?? 0;
  const maxRepos = statusData?.max_repos ?? health?.budgets?.max_repos ?? 1;
  const perRepo = statusData?.per_repo || [];

  const chartDays = useMemo(() => {
    const map = {};
    for (let i = 6; i >= 0; i--) {
      const d = new Date(Date.now() - i * 86400000);
      const iso = d.toISOString().slice(0, 10);
      const label = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
      map[iso] = { iso, date: label, tokens: 0, runs: 0, prs: 0 };
    }
    for (const r of runs) {
      const dayIso = (r.timestamp || '').slice(0, 10);
      if (map[dayIso]) {
        map[dayIso].tokens += r.tokens || 0;
        map[dayIso].runs += 1;
        if (r.status === 'pr_opened') map[dayIso].prs += 1;
      }
    }
    return Object.values(map);
  }, [runs]);

  const maxChartVal = useMemo(() => {
    if (chartMode === 'tokens') {
      return Math.max(1000, ...chartDays.map((d) => d.tokens));
    }
    return Math.max(1, ...chartDays.map((d) => d.runs));
  }, [chartDays, chartMode]);

  return (
    <div className="flex-1 overflow-y-auto custom-scroll px-4 sm:px-8 py-8">
      <div className="max-w-4xl mx-auto space-y-6">
        <div>
          <h1 className="text-[26px] font-semibold tracking-tight">Usage & Budgets</h1>
          <p className={`text-[13.5px] ${th.text2} mt-1`}>
            Daily UTC limits for <span className="font-mono-tech text-[12.5px]">{health?.gemini_model || 'gemini-4-hydrogen'}</span> · Storage:{' '}
            <span className="font-mono-tech text-[12.5px]">{statusData?.backend || 'sqlite-wal'}</span>
          </p>
        </div>

        {/* Global Daily Quotas */}
        <section className={`rounded-2xl border ${th.border} ${th.elevated} p-5 space-y-4`}>
          {[
            {
              label: 'Daily Token Budget',
              env: 'MAX_TOKENS_PER_DAY',
              val: `${tokensUsed.toLocaleString()} / ${maxTokens.toLocaleString()}`,
              pct: Math.min(100, Math.round((tokensUsed / Math.max(1, maxTokens)) * 100)),
            },
            {
              label: 'Daily Pull Request Quota',
              env: 'MAX_PRS_PER_DAY',
              val: `${prsUsed} / ${maxPrs}`,
              pct: Math.min(100, Math.round((prsUsed / Math.max(1, maxPrs)) * 100)),
            },
            {
              label: 'New Repository Creation Quota',
              env: 'MAX_REPOS_PER_DAY',
              val: `${reposCreated} / ${maxRepos}`,
              pct: Math.min(100, Math.round((reposCreated / Math.max(1, maxRepos)) * 100)),
            },
          ].map((q) => (
            <div key={q.env} className="space-y-1.5">
              <div className="flex items-center justify-between text-[13px]">
                <span className="font-medium">
                  {q.label}{' '}
                  <span className={`font-mono-tech text-[11px] ${th.text3} ml-1`}>{q.env}</span>
                </span>
                <span className="font-mono-tech">{q.val}</span>
              </div>
              <div className="h-2 rounded-full bg-white/[0.07] overflow-hidden">
                <div
                  className="h-full rounded-full transition-all duration-500"
                  style={{ width: `${q.pct}%`, backgroundColor: th.accentHex }}
                />
              </div>
            </div>
          ))}
          <p className={`text-[12px] ${th.text3} pt-2 border-t ${th.border}`}>
            Quotas reset at 00:00 UTC. Active locks: {statusData?.active_locks_count ?? 0} · DB:{' '}
            <code className="font-mono-tech">{statusData?.state_db_path || 'data/agent_state.db'}</code>
          </p>
        </section>

        {/* Per-Repo Daily Usage (New from StateStore) */}
        {perRepo.length > 0 && (
          <section className={`rounded-2xl border ${th.border} ${th.elevated} overflow-hidden`}>
            <div className={`px-5 py-3.5 border-b ${th.border}`}>
              <h2 className="text-[14.5px] font-semibold">Today's Per-Repository Usage</h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-[12.5px]">
                <thead className={`border-b ${th.border} ${th.text3} font-mono-tech text-[11px]`}>
                  <tr>
                    <th className="py-2.5 px-4 font-medium">Repository</th>
                    <th className="py-2.5 px-4 font-medium text-right">Evaluated</th>
                    <th className="py-2.5 px-4 font-medium text-right">Implemented</th>
                    <th className="py-2.5 px-4 font-medium text-right">PRs</th>
                    <th className="py-2.5 px-4 font-medium text-right">Tokens</th>
                  </tr>
                </thead>
                <tbody className={`divide-y ${th.divide}`}>
                  {perRepo.map((row) => (
                    <tr key={row.repo_full_name} className={th.hover}>
                      <td className="py-2.5 px-4 font-mono-tech">{row.repo_full_name}</td>
                      <td className="py-2.5 px-4 font-mono-tech text-right">{row.tasks_evaluated}</td>
                      <td className="py-2.5 px-4 font-mono-tech text-right">{row.tasks_implemented}</td>
                      <td className="py-2.5 px-4 font-mono-tech text-right">{row.prs_opened}</td>
                      <td className="py-2.5 px-4 font-mono-tech text-right">
                        {Number(row.tokens_spent || 0).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {/* 7-Day Activity Chart */}
        <section className={`rounded-2xl border ${th.border} ${th.elevated} p-5 space-y-4`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-[15px] font-semibold">7-Day Activity</h2>
              <p className={`text-[12px] ${th.text3}`}>
                {hoveredDay
                  ? `${hoveredDay.date}: ${hoveredDay.tokens.toLocaleString()} tokens · ${hoveredDay.runs} run(s) · ${hoveredDay.prs} PR(s)`
                  : 'Hover a bar to inspect daily tokens and runs'}
              </p>
            </div>
            <div className={`inline-flex p-0.5 rounded-full border ${th.border} ${th.canvas}`}>
              <button
                onClick={() => setChartMode('tokens')}
                className={`px-3 py-1 rounded-full text-[12px] font-medium ${
                  chartMode === 'tokens' ? th.elevated2 : th.text3
                }`}
              >
                Tokens
              </button>
              <button
                onClick={() => setChartMode('runs')}
                className={`px-3 py-1 rounded-full text-[12px] font-medium ${
                  chartMode === 'runs' ? th.elevated2 : th.text3
                }`}
              >
                Runs
              </button>
            </div>
          </div>

          <svg viewBox="0 0 680 185" className="w-full h-[185px]">
            {chartDays.map((d, idx) => {
              const val = chartMode === 'tokens' ? d.tokens : d.runs;
              const h = val === 0 ? 6 : Math.max(12, Math.min(130, (val / maxChartVal) * 130));
              const x = 35 + idx * 92;
              const y = 152 - h;
              const hov = hoveredDay?.date === d.date;
              return (
                <g
                  key={d.iso}
                  onMouseEnter={() => setHoveredDay(d)}
                  onMouseLeave={() => setHoveredDay(null)}
                  className="cursor-pointer"
                >
                  <rect
                    x={x}
                    y={y}
                    width="44"
                    height={h}
                    rx="7"
                    fill={th.accentHex}
                    opacity={val === 0 ? 0.18 : hov ? 1 : 0.72}
                  />
                  <text
                    x={x + 22}
                    y="174"
                    textAnchor="middle"
                    className="font-mono-tech text-[11px]"
                    fill="#A1A09A"
                  >
                    {d.date}
                  </text>
                </g>
              );
            })}
          </svg>
        </section>

        {/* Per-Run Table */}
        <section className={`rounded-2xl border ${th.border} ${th.elevated} overflow-hidden`}>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-[12.5px]">
              <thead className={`border-b ${th.border} ${th.text3} font-mono-tech text-[11px]`}>
                <tr>
                  <th className="py-3 px-4 font-medium">Date</th>
                  <th className="py-3 px-4 font-medium">Repository</th>
                  <th className="py-3 px-4 font-medium">Task</th>
                  <th className="py-3 px-4 font-medium text-right">Edits</th>
                  <th className="py-3 px-4 font-medium text-right">Tokens</th>
                  <th className="py-3 px-4 font-medium text-right">Status</th>
                </tr>
              </thead>
              <tbody className={`divide-y ${th.divide}`}>
                {runs.length === 0 ? (
                  <tr>
                    <td colSpan={6} className={`py-8 px-4 text-center ${th.text3}`}>
                      No run history yet.
                    </td>
                  </tr>
                ) : (
                  runs.slice(0, 25).map((r) => (
                    <tr key={r.id} className={th.hover}>
                      <td className="py-3 px-4 font-mono-tech">{shortDateLabel(r.timestamp)}</td>
                      <td className="py-3 px-4 font-mono-tech">{r.repo}</td>
                      <td className="py-3 px-4">{r.task}</td>
                      <td className={`py-3 px-4 font-mono-tech text-right ${th.text2}`}>
                        {r.edits_count || 0} file(s)
                      </td>
                      <td className="py-3 px-4 font-mono-tech text-right font-medium">
                        {(r.tokens || 0).toLocaleString()}
                      </td>
                      <td className="py-3 px-4 text-right">
                        <span className={`px-2 py-0.5 rounded-full border text-[11px] ${statusBadgeClass(r.outcome, th)}`}>
                          {friendlyOutcomeLabel(r)}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
