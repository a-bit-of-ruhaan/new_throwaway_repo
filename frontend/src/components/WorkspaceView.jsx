import React, { useState, useRef, useEffect } from 'react';
import {
  AlertTriangle,
  ArrowUp,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  FolderGit2,
  KeyRound,
  Layers,
  Play,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Square,
  Terminal,
  X,
  XCircle,
} from 'lucide-react';
import {
  LANGGRAPH_STEPS,
  TASK_CHOICES,
  downloadTextFile,
  friendlyOutcomeLabel,
  friendlyRunHeadline,
  statusBadgeClass,
} from '../utils/uiHelpers';

export default function WorkspaceView({
  th,
  health,
  reposMeta,
  selectedScopeRepo,
  effectiveTargetRepo,
  activeRunId,
  displayedRun,
  nodeStates,
  task,
  setTask,
  dryRun,
  setDryRun,
  inspectOnly,
  setInspectOnly,
  noNotify,
  setNoNotify,
  maxRetries,
  setMaxRetries,
  scaffoldIdeas,
  setScaffoldIdeas,
  proposeExtractions,
  setProposeExtractions,
  promptNote,
  setPromptNote,
  cliCommand,
  onDispatchRun,
  onTriggerBatch,
  onAbortRun,
  onDownloadReport,
  onNavigate,
  onRunCheck,
  showToast,
  artifactOpen,
  setArtifactOpen,
}) {
  const [taskMenuOpen, setTaskMenuOpen] = useState(false);
  const [showCli, setShowCli] = useState(false);
  const [showOptions, setShowOptions] = useState(false);
  const [stepsExpanded, setStepsExpanded] = useState(false);
  const [artifactTab, setArtifactTab] = useState('diff');
  const taskMenuRef = useRef(null);

  useEffect(() => {
    const onClick = (e) => {
      if (taskMenuRef.current && !taskMenuRef.current.contains(e.target)) {
        setTaskMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, []);

  useEffect(() => {
    if (activeRunId) {
      setStepsExpanded(true);
    }
  }, [activeRunId]);

  const dockerOnline = Boolean(health?.docker_healthy);
  const ghConfigured = Boolean(health?.github_token_configured);
  const geminiConfigured = Boolean(health?.gemini_api_key_configured);
  const reposCount = reposMeta?.repos?.length || 0;
  const setupComplete = ghConfigured && geminiConfigured && reposCount > 0;
  const isBusy = Boolean(activeRunId);

  const currentTaskObj = TASK_CHOICES.find((t) => t.id === task) || TASK_CHOICES[0];

  const resolvedSteps = LANGGRAPH_STEPS.map((meta) => {
    const live = displayedRun && activeRunId === displayedRun.id
      ? nodeStates?.[meta.id]
      : displayedRun?.node_states?.[meta.id];
    const outcome = live?.outcome || 'IDLE';
    return {
      ...meta,
      outcome,
      duration: live?.duration || '—',
      payload: live?.payload || {},
    };
  });

  const stepIcon = (outcome) => {
    if (outcome === 'PASS' || outcome === 'DRY-RUN' || outcome === 'DRAFT') {
      return <CheckCircle2 size={14} className="text-emerald-400 shrink-0 mt-0.5" />;
    }
    if (outcome === 'FAIL' || outcome === 'BLOCKED') {
      return <XCircle size={14} className="text-rose-400 shrink-0 mt-0.5" />;
    }
    if (outcome === 'RUNNING') {
      return <RefreshCw size={14} className={`animate-spin ${th.accentText} shrink-0 mt-0.5`} />;
    }
    return <Clock size={14} className={`${th.text3} shrink-0 mt-0.5`} />;
  };

  return (
    <div className="flex-1 min-h-0 flex overflow-hidden">
      <div className="flex-1 flex flex-col min-w-0 h-full overflow-y-auto custom-scroll">
        {!displayedRun ? (
          /* FRESH "NEW RUN" COMPOSER */
          <div className="flex-1 flex flex-col items-center justify-center px-4 py-8">
            <div className="w-full max-w-3xl space-y-5">
              {/* Friendly Header */}
              <div className="text-center space-y-2">
                <h1 className="text-[26px] sm:text-[32px] font-semibold tracking-tight">
                  What should the AI maintain today?
                </h1>
                <p className={`text-[13.5px] ${th.text2}`}>
                  {reposCount === 0 ? (
                    'Add your first GitHub repository below to get started.'
                  ) : (
                    <>
                      Target:{' '}
                      <span className="font-mono-tech text-[12.5px]">
                        {selectedScopeRepo === 'all'
                          ? `All ${reposCount} opted-in repo(s)`
                          : effectiveTargetRepo}
                      </span>{' '}
                      · {dryRun ? 'Safe Preview (Dry Run)' : 'Live PR Mode'} ·{' '}
                      {dockerOnline ? 'Docker ready' : 'Docker offline'}
                    </>
                  )}
                </p>
              </div>

              {/* Beginner 3-Step Quick Setup Guide (Shown automatically until ready) */}
              {!setupComplete && (
                <div className={`rounded-2xl border ${th.border} ${th.elevated} p-4 sm:p-5 space-y-3`}>
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <h2 className="text-[14px] font-semibold">Quick Setup Checklist (Beginner Guide)</h2>
                      <p className={`text-[12px] ${th.text3}`}>
                        Complete these 3 quick steps so the AI can safely inspect and improve your repositories.
                      </p>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-[12.5px]">
                    <button
                      onClick={() => onNavigate('settings', 'keys')}
                      className={`p-3 rounded-xl border text-left transition-colors ${
                        ghConfigured ? 'border-emerald-500/30 bg-emerald-500/10' : `${th.border} ${th.canvas} ${th.hover}`
                      }`}
                    >
                      <div className="flex items-center justify-between font-medium">
                        <span className="flex items-center gap-1.5">
                          <KeyRound size={13} /> 1. GitHub Token
                        </span>
                        {ghConfigured ? (
                          <CheckCircle2 size={14} className="text-emerald-400" />
                        ) : (
                          <span className={`text-[11px] ${th.accentText}`}>Add →</span>
                        )}
                      </div>
                      <div className={`text-[11px] ${th.text3} mt-1`}>
                        {ghConfigured ? 'Connected' : 'Needed to read repos & open PRs'}
                      </div>
                    </button>

                    <button
                      onClick={() => onNavigate('settings', 'keys')}
                      className={`p-3 rounded-xl border text-left transition-colors ${
                        geminiConfigured ? 'border-emerald-500/30 bg-emerald-500/10' : `${th.border} ${th.canvas} ${th.hover}`
                      }`}
                    >
                      <div className="flex items-center justify-between font-medium">
                        <span className="flex items-center gap-1.5">
                          <Sparkles size={13} /> 2. Gemini API Key
                        </span>
                        {geminiConfigured ? (
                          <CheckCircle2 size={14} className="text-emerald-400" />
                        ) : (
                          <span className={`text-[11px] ${th.accentText}`}>Add →</span>
                        )}
                      </div>
                      <div className={`text-[11px] ${th.text3} mt-1`}>
                        {geminiConfigured ? 'Connected' : 'Powers code planning & fixes'}
                      </div>
                    </button>

                    <button
                      onClick={() => onNavigate('repos')}
                      className={`p-3 rounded-xl border text-left transition-colors ${
                        reposCount > 0 ? 'border-emerald-500/30 bg-emerald-500/10' : `${th.border} ${th.canvas} ${th.hover}`
                      }`}
                    >
                      <div className="flex items-center justify-between font-medium">
                        <span className="flex items-center gap-1.5">
                          <FolderGit2 size={13} /> 3. Pick Repos
                        </span>
                        {reposCount > 0 ? (
                          <CheckCircle2 size={14} className="text-emerald-400" />
                        ) : (
                          <span className={`text-[11px] ${th.accentText}`}>Choose →</span>
                        )}
                      </div>
                      <div className={`text-[11px] ${th.text3} mt-1`}>
                        {reposCount > 0 ? `${reposCount} repo(s) opted in` : 'Select repos to maintain'}
                      </div>
                    </button>
                  </div>
                </div>
              )}

              {/* Docker Offline Fail-Closed Banner */}
              {!dockerOnline && !inspectOnly && (
                <div className="rounded-2xl border border-amber-500/25 bg-amber-500/10 px-4 py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-[13px]">
                  <div className="flex items-start gap-2.5 text-amber-200">
                    <AlertTriangle size={16} className="shrink-0 mt-0.5 text-amber-400" />
                    <span>
                      Docker is currently offline. For safety, code changes require Docker sandbox tests—start Docker Desktop or switch to <strong>Read-Only Inspect</strong>.
                    </span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => setInspectOnly(true)}
                      className="h-8 px-3 rounded-lg bg-white/10 hover:bg-white/15 text-[12px] font-medium"
                    >
                      Use Read-Only Inspect
                    </button>
                    <button
                      onClick={onRunCheck}
                      className={`h-8 px-3 rounded-lg text-[12px] font-medium ${th.accentBg}`}
                    >
                      Re-check Docker
                    </button>
                  </div>
                </div>
              )}

              {/* Signature Rounded AI Composer Box */}
              <div className={`rounded-[24px] border ${th.border} ${th.elevated} p-3.5 sm:p-4 shadow-xl space-y-3`}>
                <textarea
                  rows={2}
                  value={promptNote}
                  onChange={(e) => setPromptNote(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      onDispatchRun();
                    }
                  }}
                  placeholder="Optional note for yourself (e.g. Preview documentation updates on my demo repo)..."
                  className={`w-full bg-transparent resize-none px-2 pt-1 text-[14.5px] leading-relaxed focus:outline-none placeholder:${th.text3}`}
                />

                {/* Optional Advanced Options Drawer */}
                {showOptions && (
                  <div className={`mx-1 p-3 rounded-xl border ${th.border} ${th.canvas} grid grid-cols-1 sm:grid-cols-2 gap-3 text-[12px]`}>
                    <label className="flex items-center justify-between gap-2">
                      <span className={th.text2}>Max fix retries (1–10)</span>
                      <input
                        type="number"
                        min={1}
                        max={10}
                        value={maxRetries}
                        onChange={(e) => setMaxRetries(Math.max(1, Math.min(10, Number(e.target.value) || 3)))}
                        className={`w-16 h-7 px-2 rounded-lg border ${th.border} ${th.elevated} font-mono-tech text-right`}
                      />
                    </label>
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={noNotify}
                        onChange={(e) => setNoNotify(e.target.checked)}
                        className="rounded"
                      />
                      <span className={th.text2}>Skip Discord notification (--no-notify)</span>
                    </label>
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={proposeExtractions}
                        onChange={(e) => setProposeExtractions(e.target.checked)}
                        className="rounded"
                      />
                      <span className={th.text2}>Scan for reusable module extractions</span>
                    </label>
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={scaffoldIdeas}
                        onChange={(e) => setScaffoldIdeas(e.target.checked)}
                        className="rounded"
                      />
                      <span className={th.text2}>Scaffold approved IDEAS_REPO issues</span>
                    </label>
                    <div className={`sm:col-span-2 pt-2 border-t ${th.border} flex flex-wrap items-center justify-between gap-2`}>
                      <span className={th.text3}>
                        Need checkpoint resume & circuit-breaker across all repos?
                      </span>
                      <button
                        type="button"
                        onClick={onTriggerBatch}
                        className={`h-7 px-3 rounded-lg border ${th.border} ${th.elevated} ${th.hover} font-medium flex items-center gap-1.5`}
                      >
                        <Layers size={12} className={th.accentText} />
                        Trigger Daily Batch (--resume)
                      </button>
                    </div>
                  </div>
                )}

                {/* Collapsible CLI Command Preview */}
                {showCli && (
                  <div className={`mx-1 px-3 py-2 rounded-xl border ${th.border} ${th.canvas} flex items-center justify-between gap-2`}>
                    <code className={`font-mono-tech text-[12px] ${th.text2} overflow-x-auto whitespace-nowrap`}>
                      {cliCommand}
                    </code>
                    <button
                      onClick={() => {
                        navigator.clipboard?.writeText(cliCommand).catch(() => {});
                        showToast('Copied CLI command');
                      }}
                      className={`h-7 px-2.5 rounded-lg ${th.elevated2} text-[11.5px] flex items-center gap-1 shrink-0`}
                    >
                      <Copy size={12} /> Copy
                    </button>
                  </div>
                )}

                {/* Composer Toolbar */}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {/* Task Picker Pill */}
                    <div className="relative" ref={taskMenuRef}>
                      <button
                        onClick={() => setTaskMenuOpen((o) => !o)}
                        className={`h-8 px-3 rounded-full border ${th.border} ${th.elevated2} text-[12.5px] font-medium flex items-center gap-1.5`}
                        title="Choose what kind of improvement to run"
                      >
                        <span>{currentTaskObj.short}</span>
                        <ChevronDown size={13} className={th.text3} />
                      </button>
                      {taskMenuOpen && (
                        <div className={`absolute left-0 bottom-10 w-72 rounded-2xl border ${th.border} ${th.elevated} shadow-2xl p-1.5 z-40`}>
                          {TASK_CHOICES.map((t) => (
                            <button
                              key={t.id}
                              onClick={() => {
                                setTask(t.id);
                                setTaskMenuOpen(false);
                              }}
                              className={`w-full text-left px-3 py-2 rounded-xl ${
                                task === t.id ? th.elevated2 : th.hover
                              }`}
                            >
                              <div className="flex items-center justify-between text-[12.5px] font-medium">
                                <span>{t.label}</span>
                                <span className={`font-mono-tech text-[10.5px] ${th.text3}`}>{t.id}</span>
                              </div>
                              <div className={`text-[11px] ${th.text3} mt-0.5`}>{t.desc}</div>
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    {/* Safe Preview Toggle */}
                    <button
                      onClick={() => setDryRun((v) => !v)}
                      className={`h-8 px-3 rounded-full border text-[12px] font-medium transition-colors flex items-center gap-1.5 ${
                        dryRun
                          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25'
                          : 'bg-amber-500/15 text-amber-300 border-amber-500/25'
                      }`}
                      title={
                        dryRun
                          ? 'Safe Preview is ON: tests locally without pushing or opening PRs'
                          : 'Live PR Mode: will push an ai/ branch and open a PR if all gates pass'
                      }
                    >
                      <ShieldCheck size={12} />
                      <span>{dryRun ? 'Safe Preview ON' : 'Live PR Mode'}</span>
                    </button>

                    {/* Read-Only Inspect Toggle */}
                    <button
                      onClick={() => setInspectOnly((v) => !v)}
                      className={`h-8 px-3 rounded-full border text-[12px] font-medium transition-colors ${
                        inspectOnly ? th.accentSoft : `${th.border} ${th.text2} ${th.hover}`
                      }`}
                      title="Only scan & analyze without editing any files"
                    >
                      Read-Only
                    </button>

                    <button
                      onClick={() => setShowOptions((v) => !v)}
                      className={`h-8 px-2.5 rounded-full border text-[12px] flex items-center gap-1 transition-colors ${
                        showOptions ? th.accentSoft : `${th.border} ${th.text2} ${th.hover}`
                      }`}
                      title="More options & batch trigger"
                    >
                      <SlidersHorizontal size={12} />
                      <span className="hidden sm:inline">Options</span>
                    </button>

                    <button
                      onClick={() => setShowCli((v) => !v)}
                      className={`h-8 w-8 rounded-full border flex items-center justify-center transition-colors ${
                        showCli ? th.accentSoft : `${th.border} ${th.text2} ${th.hover}`
                      }`}
                      title="Show equivalent terminal command"
                    >
                      <Terminal size={13} />
                    </button>
                  </div>

                  {/* Primary Run Button */}
                  <button
                    onClick={() => onDispatchRun()}
                    disabled={isBusy || reposCount === 0}
                    className={`h-9 px-4 rounded-full flex items-center gap-1.5 text-[12.5px] font-semibold transition-all disabled:opacity-40 ${th.accentBg}`}
                    title={reposCount === 0 ? 'Add a repository first' : 'Start Agent Run'}
                  >
                    <Play size={13} fill="currentColor" />
                    <span>Run</span>
                  </button>
                </div>
              </div>

              {/* 4 Beginner Quick-Start Suggestion Cards */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {[
                  {
                    label: 'Safe dry-run preview',
                    desc: 'Test what the AI would improve without touching GitHub',
                    sub: 'auto · Safe Preview',
                    opts: { task: 'auto', dryRun: true, inspectOnly: false },
                  },
                  {
                    label: 'Read-only health scan',
                    desc: 'Inspect files & CVE advisories even if Docker is offline',
                    sub: 'inspect-only · 0 edits',
                    opts: { task: 'auto', dryRun: true, inspectOnly: true },
                  },
                  {
                    label: 'Sync README & docs',
                    desc: 'Check for outdated instructions or version labels',
                    sub: 'docs_sync · Safe Preview',
                    opts: { task: 'docs_sync', dryRun: true, inspectOnly: false },
                  },
                  {
                    label: 'Scan dependencies & CVEs',
                    desc: 'Query OSV security advisories for pinned packages',
                    sub: 'dependency_update · Safe Preview',
                    opts: { task: 'dependency_update', dryRun: true, inspectOnly: false },
                  },
                ].map((chip) => (
                  <button
                    key={chip.label}
                    disabled={isBusy || reposCount === 0}
                    onClick={() => onDispatchRun(null, chip.opts)}
                    className={`text-left px-4 py-3 rounded-2xl border ${th.border} ${th.elevated} ${th.hover} transition-colors flex items-center justify-between gap-3 disabled:opacity-40`}
                  >
                    <div className="min-w-0">
                      <div className="text-[13px] font-medium">{chip.label}</div>
                      <div className={`text-[11.5px] ${th.text2} mt-0.5 truncate`}>{chip.desc}</div>
                      <div className={`font-mono-tech text-[10.5px] ${th.text3} mt-1`}>{chip.sub}</div>
                    </div>
                    <ChevronRight size={14} className={`${th.text3} shrink-0`} />
                  </button>
                ))}
              </div>
            </div>
          </div>
        ) : (
          /* ACTIVE / SELECTED RUN CONVERSATIONAL THREAD */
          <div className="flex-1 flex flex-col justify-between">
            <div className="w-full max-w-3xl mx-auto px-4 sm:px-6 py-7 space-y-6">
              {/* Operator Request Bubble */}
              <div className="flex justify-end">
                <div className={`max-w-[85%] rounded-2xl rounded-tr-sm px-4 py-3 border ${th.border} ${th.elevated2} space-y-1.5`}>
                  <div className="text-[14px] leading-relaxed">
                    Run <span className="font-semibold">{displayedRun.task}</span> on{' '}
                    <span className="font-mono-tech text-[13px]">{displayedRun.repo}</span>
                  </div>
                  <div className={`flex flex-wrap items-center gap-2 font-mono-tech text-[11px] ${th.text3}`}>
                    <span>{displayedRun.id}</span>
                    <span>·</span>
                    <span>{displayedRun.dry_run ? 'Safe Preview (--dry-run)' : 'Live PR Mode'}</span>
                    {displayedRun.inspect_only && <span>· Read-Only (--inspect-only)</span>}
                  </div>
                </div>
              </div>

              {/* Agent Response Stream */}
              <div className="flex items-start gap-3.5">
                <div className={`w-7 h-7 rounded-full flex items-center justify-center shrink-0 mt-0.5 border ${th.accentSoft}`}>
                  <Sparkles size={13} />
                </div>
                <div className="flex-1 min-w-0 space-y-4">
                  {/* Collapsible 8-Step Execution Accordion */}
                  <div className={`rounded-2xl border ${th.border} ${th.elevated} overflow-hidden`}>
                    <div className={`px-4 py-2.5 flex items-center justify-between gap-2 text-[12.5px] ${th.text2}`}>
                      <button
                        onClick={() => setStepsExpanded((e) => !e)}
                        className="flex-1 flex items-center justify-between text-left"
                      >
                        <span className="flex items-center gap-2">
                          {displayedRun.outcome === 'RUNNING' ? (
                            <RefreshCw size={13} className={`animate-spin ${th.accentText}`} />
                          ) : (
                            <CheckCircle2
                              size={13}
                              className={
                                displayedRun.outcome === 'BLOCKED' || displayedRun.outcome === 'FAIL'
                                  ? 'text-rose-400'
                                  : 'text-emerald-400'
                              }
                            />
                          )}
                          <span className="font-medium">
                            {displayedRun.outcome === 'RUNNING'
                              ? 'Agent is running 8-step safety pipeline...'
                              : `Pipeline finished in ${displayedRun.duration} · ${(displayedRun.tokens || 0).toLocaleString()} tokens`}
                          </span>
                        </span>
                        {stepsExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                      </button>

                      {activeRunId === displayedRun.id && (
                        <button
                          onClick={onAbortRun}
                          className="ml-2 h-7 px-2.5 rounded-lg bg-rose-500/15 text-rose-300 border border-rose-500/30 text-[11.5px] font-medium flex items-center gap-1"
                        >
                          <Square size={10} fill="currentColor" /> Cancel
                        </button>
                      )}
                    </div>

                    {stepsExpanded && (
                      <div className={`px-4 py-3 border-t ${th.border} space-y-2.5`}>
                        {resolvedSteps.map((st) => (
                          <div key={st.id} className="flex items-start gap-2.5 text-[12.5px]">
                            {stepIcon(st.outcome)}
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-medium">{st.label}</span>
                                <span className={`font-mono-tech text-[11px] ${th.text3}`}>
                                  {st.outcome} · {st.duration}
                                </span>
                              </div>
                              <div className={`text-[11.5px] ${th.text3} mt-0.5`}>
                                {st.payload?.reason || st.payload?.status || st.desc}
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Plain-English Run Summary */}
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-[17px] font-semibold">{friendlyRunHeadline(displayedRun)}</h2>
                      <span className={`px-2.5 py-0.5 rounded-full border text-[11px] font-medium ${statusBadgeClass(displayedRun.outcome, th)}`}>
                        {friendlyOutcomeLabel(displayedRun)}
                      </span>
                    </div>
                    <p className={`text-[14px] ${th.text2} leading-relaxed`}>
                      {displayedRun.osv_detail || displayedRun.outcome_detail}
                    </p>
                  </div>

                  {/* OSV Warning Callout if Unknown/Vulnerable/Failed */}
                  {(displayedRun.osv_status === 'unknown' ||
                    displayedRun.osv_status === 'check_failed' ||
                    displayedRun.osv_status === 'vulnerable') && (
                    <div className="rounded-xl border border-amber-500/25 bg-amber-500/10 p-3.5 flex items-start gap-2.5 text-[12.5px] text-amber-200">
                      <AlertTriangle size={15} className="text-amber-400 shrink-0 mt-0.5" />
                      <div>
                        <span className="font-semibold uppercase mr-1.5">OSV {displayedRun.osv_status}:</span>
                        <span>{displayedRun.osv_detail}</span>
                      </div>
                    </div>
                  )}

                  {/* Clickable Artifact Card */}
                  {displayedRun.outcome !== 'RUNNING' && (
                    <div
                      onClick={() => {
                        setArtifactOpen(true);
                        setArtifactTab('diff');
                      }}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          setArtifactOpen(true);
                          setArtifactTab('diff');
                        }
                      }}
                      className={`w-full text-left rounded-2xl border ${th.border} ${th.elevated} ${th.hover} p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 transition-colors cursor-pointer`}
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <div className={`w-10 h-10 rounded-xl border ${th.border} ${th.canvas} flex items-center justify-center shrink-0`}>
                          <FileCode2 size={18} className={th.accentText} />
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono-tech text-[13px] font-medium truncate">
                              {displayedRun.branch || '—'}
                            </span>
                            {displayedRun.pr_url && (
                              <a
                                href={displayedRun.pr_url}
                                target="_blank"
                                rel="noreferrer"
                                onClick={(e) => e.stopPropagation()}
                                className={`text-[11.5px] ${th.accentText} inline-flex items-center gap-1 hover:underline`}
                              >
                                PR #{displayedRun.pr_number} <ExternalLink size={11} />
                              </a>
                            )}
                          </div>
                          <div className={`font-mono-tech text-[11.5px] ${th.text3} mt-1 flex flex-wrap items-center gap-2.5`}>
                            <span>{displayedRun.edits_count || 0} file(s)</span>
                            <span>·</span>
                            <span className="text-emerald-400">+{displayedRun.diff_lines || 0} lines</span>
                            <span>·</span>
                            <span>
                              {(displayedRun.push_gate || []).filter((g) => g.state === 'PASS').length}/
                              {(displayedRun.push_gate || []).length} Gates Passed
                            </span>
                          </div>
                        </div>
                      </div>
                      <span className={`text-[12.5px] font-medium ${th.accentText} shrink-0 flex items-center gap-1`}>
                        Open Diff & Report <ChevronRight size={14} />
                      </span>
                    </div>
                  )}
                </div>
              </div>
            </div>

            {/* Docked Quick Follow-up Bar */}
            <div className={`sticky bottom-0 px-4 py-3 ${th.canvas} border-t ${th.border}`}>
              <div className={`max-w-3xl mx-auto rounded-2xl border ${th.border} ${th.elevated} px-3 py-2 flex items-center gap-2`}>
                <input
                  type="text"
                  value={promptNote}
                  onChange={(e) => setPromptNote(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') onDispatchRun();
                  }}
                  placeholder={`Run another ${currentTaskObj.short} check on ${
                    selectedScopeRepo === 'all' ? 'all opted-in repos' : effectiveTargetRepo || 'selected repo'
                  } (${dryRun ? 'Safe Preview' : 'Live PR'})...`}
                  className={`flex-1 bg-transparent text-[13.5px] focus:outline-none px-1 placeholder:${th.text3}`}
                />
                <button
                  onClick={() => onDispatchRun()}
                  disabled={isBusy || reposCount === 0}
                  className={`h-8 w-8 rounded-full flex items-center justify-center shrink-0 disabled:opacity-40 ${th.accentBg}`}
                  title="Run again"
                >
                  <ArrowUp size={15} />
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* SLIDE-OUT ARTIFACT PANEL (Diff, Safety Gates, Export) */}
      {artifactOpen && displayedRun && (
        <aside className={`fixed inset-0 z-40 lg:static lg:w-[48%] xl:w-[45%] border-l ${th.border} ${th.sidebar} flex flex-col`}>
          <div className={`h-[52px] px-4 border-b ${th.border} flex items-center justify-between gap-2`}>
            <div className="flex items-center gap-1">
              {[
                { id: 'diff', label: 'Code Diff' },
                { id: 'safety', label: 'Safety & Context' },
                { id: 'export', label: 'Export' },
              ].map((tab) => (
                <button
                  key={tab.id}
                  onClick={() => setArtifactTab(tab.id)}
                  className={`px-3 py-1.5 rounded-lg text-[12.5px] font-medium transition-colors ${
                    artifactTab === tab.id ? th.activeNav : `${th.text2} ${th.hover}`
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            <button onClick={() => setArtifactOpen(false)} className={`p-1.5 rounded-lg ${th.text2} ${th.hover}`}>
              <X size={16} />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-5 space-y-5 custom-scroll">
            {artifactTab === 'diff' && (
              <>
                {!displayedRun.files || displayedRun.files.length === 0 ? (
                  <div className={`p-6 rounded-2xl border ${th.border} ${th.elevated} text-[13px] ${th.text2} text-center`}>
                    No files were modified during this run.
                  </div>
                ) : (
                  displayedRun.files.map((file) => (
                    <div key={file.path} className={`rounded-2xl border ${th.border} overflow-hidden ${th.canvas}`}>
                      <div className={`px-3.5 py-2 border-b ${th.border} ${th.elevated} font-mono-tech text-[12px] flex items-center gap-2`}>
                        <FileCode2 size={13} className={th.accentText} />
                        <span>{file.path}</span>
                      </div>
                      <div className="p-2.5 font-mono-tech text-[12px] leading-relaxed overflow-x-auto">
                        {(file.lines || []).map((line, i) => {
                          if (line.type === 'hunk') {
                            return (
                              <div key={i} className={`px-2 py-0.5 ${th.text3}`}>
                                {line.text}
                              </div>
                            );
                          }
                          const cls =
                            line.type === 'add'
                              ? 'bg-emerald-500/12 text-emerald-300'
                              : line.type === 'del'
                              ? 'bg-rose-500/12 text-rose-300'
                              : th.text2;
                          return (
                            <div key={i} className={`flex px-2 ${cls}`}>
                              <span className={`w-7 shrink-0 text-right pr-2 select-none ${th.text3}`}>{line.o}</span>
                              <span className={`w-7 shrink-0 text-right pr-2 select-none ${th.text3}`}>{line.n}</span>
                              <span className="w-4 shrink-0 select-none">
                                {line.type === 'add' ? '+' : line.type === 'del' ? '-' : ' '}
                              </span>
                              <span className="whitespace-pre">{line.text}</span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))
                )}
              </>
            )}

            {artifactTab === 'safety' && (
              <div className="space-y-5">
                <div>
                  <h3 className={`text-[12px] font-semibold uppercase tracking-wider ${th.text3} mb-2.5`}>
                    6-Point Fail-Closed Push Gate
                  </h3>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {(displayedRun.push_gate || []).map((g, i) => (
                      <div key={i} className={`p-3 rounded-xl border ${th.border} ${th.elevated} flex items-start gap-2.5 text-[12.5px]`}>
                        {g.state === 'PASS' ? (
                          <CheckCircle2 size={15} className="text-emerald-400 shrink-0 mt-0.5" />
                        ) : g.state === 'SKIP' ? (
                          <Clock size={15} className={`${th.text3} shrink-0 mt-0.5`} />
                        ) : (
                          <XCircle size={15} className="text-rose-400 shrink-0 mt-0.5" />
                        )}
                        <div>
                          <div className="font-medium">{g.label}</div>
                          <div className={`text-[11.5px] ${th.text3} mt-0.5`}>{g.detail}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {displayedRun.context && (
                  <div>
                    <h3 className={`text-[12px] font-semibold uppercase tracking-wider ${th.text3} mb-2.5`}>
                      Context Inventory Snapshot
                    </h3>
                    <div className={`p-4 rounded-2xl border ${th.border} ${th.elevated} space-y-3 text-[12.5px]`}>
                      {[
                        {
                          label: 'Files Inspected',
                          val: `${displayedRun.context.files} / ${displayedRun.context.max_files}`,
                          pct: Math.min(100, Math.round((displayedRun.context.files / Math.max(1, displayedRun.context.max_files)) * 100)),
                        },
                        {
                          label: 'Prompt Characters',
                          val: `${displayedRun.context.chars.toLocaleString()} / ${displayedRun.context.max_chars.toLocaleString()}`,
                          pct: Math.min(100, Math.round((displayedRun.context.chars / Math.max(1, displayedRun.context.max_chars)) * 100)),
                        },
                      ].map((m) => (
                        <div key={m.label} className="space-y-1">
                          <div className="flex justify-between">
                            <span className={th.text2}>{m.label}</span>
                            <span className="font-mono-tech">{m.val}</span>
                          </div>
                          <div className="h-1.5 rounded-full bg-white/[0.08] overflow-hidden">
                            <div className="h-full rounded-full" style={{ width: `${m.pct}%`, backgroundColor: th.accentHex }} />
                          </div>
                        </div>
                      ))}
                      <div className={`pt-2 border-t ${th.border} font-mono-tech text-[11px] ${th.text3}`}>
                        Excluded: {displayedRun.context.excluded}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {artifactTab === 'export' && (
              <div className="space-y-3">
                <button
                  onClick={() => onDownloadReport(displayedRun, 'md')}
                  className={`w-full p-4 rounded-2xl border ${th.border} ${th.elevated} ${th.hover} flex items-center justify-between text-[13.5px]`}
                >
                  <span className="flex items-center gap-2.5 font-medium">
                    <Download size={16} className={th.accentText} /> Preview / Download Markdown (.md)
                  </span>
                  <ChevronRight size={15} className={th.text3} />
                </button>
                <button
                  onClick={() => onDownloadReport(displayedRun, 'json')}
                  className={`w-full p-4 rounded-2xl border ${th.border} ${th.elevated} ${th.hover} flex items-center justify-between text-[13.5px]`}
                >
                  <span className="flex items-center gap-2.5 font-medium">
                    <Download size={16} className={th.accentText} /> Preview / Download JSON Report (.json)
                  </span>
                  <ChevronRight size={15} className={th.text3} />
                </button>
                <button
                  onClick={() => {
                    downloadTextFile(
                      `${displayedRun.id}-local.json`,
                      JSON.stringify(displayedRun, null, 2),
                      'application/json'
                    );
                    showToast('Saved run JSON');
                  }}
                  className={`w-full p-4 rounded-2xl border ${th.border} ${th.elevated} ${th.hover} flex items-center justify-between text-[13.5px]`}
                >
                  <span className="flex items-center gap-2.5 font-medium">
                    <Copy size={16} className={th.accentText} /> Quick Save Snapshot (.json)
                  </span>
                  <span className={`font-mono-tech text-[11px] ${th.text3}`}>{displayedRun.id}</span>
                </button>
              </div>
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
