import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Layers,
  Search,
  X,
  XCircle,
} from 'lucide-react';
import {
  dateGroupLabel,
  friendlyOutcomeLabel,
  friendlyRunHeadline,
  statusBadgeClass,
} from '../utils/uiHelpers';

export default function ChangesView({
  th,
  runs,
  batches,
  selectedScopeRepo,
  onOpenInWorkspace,
  onDownloadReport,
}) {
  const [tab, setTab] = useState('runs'); // 'runs' | 'batches'
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('All');
  const [drawerRun, setDrawerRun] = useState(null);

  const scopedRuns = useMemo(() => {
    if (selectedScopeRepo === 'all') return runs;
    return runs.filter((r) => r.repo.toLowerCase() === selectedScopeRepo.toLowerCase());
  }, [runs, selectedScopeRepo]);

  const filteredRuns = useMemo(() => {
    return scopedRuns.filter((r) => {
      if (filter === 'PR Opened' && r.status !== 'pr_opened') return false;
      if (filter === 'Dry Run' && r.outcome !== 'DRY-RUN') return false;
      if (filter === 'No Action' && r.status !== 'no_action') return false;
      if (filter === 'Blocked' && !['BLOCKED', 'FAIL'].includes(r.outcome)) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return (
          r.repo.toLowerCase().includes(q) ||
          r.task.toLowerCase().includes(q) ||
          (r.branch || '').toLowerCase().includes(q) ||
          (r.outcome_detail || '').toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [scopedRuns, filter, search]);

  const groupedRuns = useMemo(() => {
    const order = [];
    const map = {};
    filteredRuns.forEach((r) => {
      const grp = dateGroupLabel(r.timestamp);
      if (!map[grp]) {
        map[grp] = [];
        order.push({ date: grp, items: map[grp] });
      }
      map[grp].push(r);
    });
    return order;
  }, [filteredRuns]);

  return (
    <div className="flex-1 overflow-y-auto custom-scroll px-4 sm:px-8 py-8">
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
          <div>
            <h1 className="text-[26px] font-semibold tracking-tight">Changes & History</h1>
            <p className={`text-[13.5px] ${th.text2} mt-1`}>
              Showing activity for{' '}
              <span className="font-mono-tech text-[12.5px]">
                {selectedScopeRepo === 'all' ? 'All Opted-in Repos' : selectedScopeRepo}
              </span>
            </p>
          </div>
          <div className={`inline-flex p-1 rounded-full border ${th.border} ${th.elevated} self-start`}>
            <button
              onClick={() => setTab('runs')}
              className={`px-3.5 py-1 rounded-full text-[12.5px] font-medium ${
                tab === 'runs' ? th.activeNav : th.text3
              }`}
            >
              Individual Runs ({scopedRuns.length})
            </button>
            <button
              onClick={() => setTab('batches')}
              className={`px-3.5 py-1 rounded-full text-[12.5px] font-medium ${
                tab === 'batches' ? th.activeNav : th.text3
              }`}
            >
              Batch History ({batches.length})
            </button>
          </div>
        </div>

        {tab === 'runs' ? (
          <>
            {/* Search & Filter Chips */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="relative flex-1 max-w-sm">
                <Search size={14} className={`absolute left-3.5 top-3 ${th.text3}`} />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search repos, branches, tasks..."
                  className={`w-full h-10 pl-9 pr-3 rounded-xl border ${th.border} ${th.elevated} text-[13px] focus:outline-none`}
                />
              </div>
              <div className="flex flex-wrap gap-1.5">
                {['All', 'PR Opened', 'Dry Run', 'No Action', 'Blocked'].map((st) => (
                  <button
                    key={st}
                    onClick={() => setFilter(st)}
                    className={`h-8 px-3 rounded-full text-[12px] font-medium border transition-colors ${
                      filter === st ? th.accentSoft : `${th.border} ${th.elevated} ${th.text2} ${th.hover}`
                    }`}
                  >
                    {st}
                  </button>
                ))}
              </div>
            </div>

            {/* Date-Grouped Timeline */}
            <div className="space-y-7">
              {groupedRuns.map((grp) => (
                <div key={grp.date} className="space-y-2.5">
                  <h2 className={`text-[12px] font-semibold uppercase tracking-wider ${th.text3}`}>
                    {grp.date}
                  </h2>
                  <div className={`rounded-2xl border ${th.border} ${th.elevated} divide-y ${th.divide} overflow-hidden`}>
                    {grp.items.map((item) => (
                      <button
                        key={item.id}
                        onClick={() => setDrawerRun(item)}
                        className={`w-full text-left p-4 sm:p-5 ${th.hover} transition-colors flex flex-col sm:flex-row sm:items-center justify-between gap-3`}
                      >
                        <div className="space-y-1 min-w-0">
                          <div className="flex flex-wrap items-center gap-2 text-[11.5px] font-mono-tech">
                            <span className={th.text2}>{item.repo}</span>
                            <span className={th.text3}>·</span>
                            <span className={th.text3}>{item.task}</span>
                            <span className={th.text3}>·</span>
                            <span className={th.text3}>{item.timestamp}</span>
                            {(item.osv_status === 'unknown' || item.osv_status === 'check_failed') && (
                              <span className="text-amber-400 inline-flex items-center gap-1">
                                <AlertTriangle size={11} /> OSV {item.osv_status}
                              </span>
                            )}
                          </div>
                          <div className="text-[14.5px] font-medium">{friendlyRunHeadline(item)}</div>
                          <div className={`font-mono-tech text-[11.5px] ${th.text3} flex flex-wrap items-center gap-3`}>
                            <span>{item.branch || '—'}</span>
                            <span>{item.edits_count || 0} file(s) · +{item.diff_lines || 0} lines</span>
                            <span>{(item.tokens || 0).toLocaleString()} tokens</span>
                          </div>
                        </div>
                        <span className={`self-start sm:self-center shrink-0 px-2.5 py-0.5 rounded-full border text-[11.5px] font-medium ${statusBadgeClass(item.outcome, th)}`}>
                          {friendlyOutcomeLabel(item)}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              ))}
              {groupedRuns.length === 0 && (
                <div className={`p-10 rounded-2xl border ${th.border} ${th.elevated} text-center text-[13.5px] ${th.text2}`}>
                  No matching runs recorded yet. Launch a Safe Preview from the Run Agent page.
                </div>
              )}
            </div>
          </>
        ) : (
          <div className={`rounded-2xl border ${th.border} ${th.elevated} divide-y ${th.divide} overflow-hidden`}>
            {batches.length === 0 ? (
              <div className={`p-10 text-center text-[13.5px] ${th.text2}`}>
                No batch runs recorded yet. Use <strong>Trigger Daily Batch</strong> in Run Agent Options or run{' '}
                <code className="font-mono-tech">python -m src.main --all</code>.
              </div>
            ) : (
              batches.map((b) => {
                const dur =
                  b.finished_at && b.started_at
                    ? `${Math.max(0.1, b.finished_at - b.started_at).toFixed(1)}s`
                    : 'Running';
                const repoCount = Array.isArray(b.metadata?.repos) ? b.metadata.repos.length : 0;
                return (
                  <div key={b.batch_id} className="p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-1 min-w-0">
                      <div className="flex items-center gap-2 font-mono-tech text-[12px]">
                        <Layers size={13} className={th.accentText} />
                        <span className="font-medium">{b.batch_id}</span>
                        <span className={th.text3}>·</span>
                        <span className={th.text3}>{b.usage_date} UTC</span>
                        <span className={th.text3}>·</span>
                        <span className={th.text3}>{dur}</span>
                      </div>
                      <div className={`text-[12.5px] ${th.text2}`}>
                        {repoCount} repo(s) · task={b.metadata?.task || 'auto'} ·{' '}
                        {b.metadata?.dry_run ? 'Safe Preview' : 'Live PR'} · resume={String(b.metadata?.resume ?? true)}
                      </div>
                      {b.stopped_reason && (
                        <div className="text-[12px] text-amber-300">Stopped: {b.stopped_reason}</div>
                      )}
                    </div>
                    <span
                      className={`self-start sm:self-center px-2.5 py-0.5 rounded-full border text-[11.5px] font-medium ${
                        b.status === 'completed'
                          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25'
                          : b.status === 'failed'
                          ? 'bg-rose-500/15 text-rose-300 border-rose-500/25'
                          : 'bg-amber-500/15 text-amber-300 border-amber-500/25'
                      }`}
                    >
                      {b.status}
                    </span>
                  </div>
                );
              })
            )}
          </div>
        )}
      </div>

      {/* SLIDE-OVER DETAIL DRAWER */}
      {drawerRun && (
        <div onClick={() => setDrawerRun(null)} className="fixed inset-0 z-50 bg-black/60 flex justify-end">
          <div onClick={(e) => e.stopPropagation()} className={`w-full max-w-xl h-full border-l ${th.border} ${th.sidebar} flex flex-col`}>
            <div className={`px-5 py-4 border-b ${th.border} flex items-start justify-between gap-3`}>
              <div>
                <div className="flex items-center gap-2 mb-1">
                  <span className={`px-2 py-0.5 rounded-full border text-[11px] font-medium ${statusBadgeClass(drawerRun.outcome, th)}`}>
                    {friendlyOutcomeLabel(drawerRun)}
                  </span>
                  <span className={`font-mono-tech text-[11.5px] ${th.text3}`}>{drawerRun.timestamp}</span>
                </div>
                <h3 className="text-[16px] font-semibold">{friendlyRunHeadline(drawerRun)}</h3>
              </div>
              <button onClick={() => setDrawerRun(null)} className={`p-1.5 rounded-lg ${th.text2} ${th.hover}`}>
                <X size={16} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-5 custom-scroll">
              <p className={`text-[13.5px] ${th.text2} leading-relaxed`}>
                {drawerRun.osv_detail || drawerRun.outcome_detail}
              </p>
              <div className="grid grid-cols-2 gap-2">
                {(drawerRun.push_gate || []).map((g, i) => (
                  <div key={i} className={`p-2.5 rounded-xl border ${th.border} ${th.elevated} text-[12px] flex items-center gap-2`}>
                    {g.state === 'PASS' ? (
                      <CheckCircle2 size={14} className="text-emerald-400 shrink-0" />
                    ) : g.state === 'SKIP' ? (
                      <Clock size={14} className={`${th.text3} shrink-0`} />
                    ) : (
                      <XCircle size={14} className="text-rose-400 shrink-0" />
                    )}
                    <span className="truncate">{g.label}</span>
                  </div>
                ))}
              </div>
              {(drawerRun.files || []).map((f) => (
                <div key={f.path} className={`rounded-xl border ${th.border} ${th.canvas} overflow-hidden`}>
                  <div className={`px-3 py-1.5 border-b ${th.border} ${th.elevated} font-mono-tech text-[11.5px]`}>
                    {f.path}
                  </div>
                  <div className="p-2 font-mono-tech text-[11.5px] overflow-x-auto">
                    {(f.lines || []).map((l, i) => (
                      <div
                        key={i}
                        className={`px-2 ${
                          l.type === 'add'
                            ? 'bg-emerald-500/12 text-emerald-300'
                            : l.type === 'del'
                            ? 'bg-rose-500/12 text-rose-300'
                            : th.text3
                        }`}
                      >
                        {l.type === 'add' ? `+ ${l.text}` : l.type === 'del' ? `- ${l.text}` : l.text}
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>

            <div className={`px-5 py-3.5 border-t ${th.border} flex items-center justify-between gap-2`}>
              <button
                onClick={() => {
                  onOpenInWorkspace(drawerRun.id);
                  setDrawerRun(null);
                }}
                className={`h-8 px-3.5 rounded-full text-[12px] font-medium flex items-center gap-1.5 ${th.accentBg}`}
              >
                Open in Workspace <ExternalLink size={12} />
              </button>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => onDownloadReport(drawerRun, 'md')}
                  className={`h-8 px-3 rounded-full border ${th.border} ${th.hover} text-[12px]`}
                >
                  .md
                </button>
                <button
                  onClick={() => onDownloadReport(drawerRun, 'json')}
                  className={`h-8 px-3 rounded-full border ${th.border} ${th.hover} text-[12px]`}
                >
                  .json
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
