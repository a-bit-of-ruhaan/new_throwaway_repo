import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  ChevronDown,
  Layers,
  Menu,
  PanelLeftOpen,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import {
  api,
  ApiError,
  getStoredControlToken,
  setStoredControlToken,
  subscribeRunStream,
} from './api/client';
import ChangesView from './components/ChangesView';
import {
  AuthUnlockOverlay,
  CommandPaletteModal,
  DangerConfirmModal,
  ExportPreviewModal,
  LiveConsoleDrawer,
} from './components/Modals';
import ReposView from './components/ReposView';
import SettingsView from './components/SettingsView';
import Sidebar from './components/Sidebar';
import UsageView from './components/UsageView';
import WorkspaceView from './components/WorkspaceView';
import { getThemeTokens } from './utils/uiHelpers';

export default function AgentControlPlane() {
  // 2-dot Dark-Only Palette Switcher ('charcoal' | 'midnight')
  const [palette, setPalette] = useState(() => {
    try {
      const saved = window.localStorage.getItem('control_plane_palette');
      return saved === 'midnight' ? 'midnight' : 'charcoal';
    } catch {
      return 'charcoal';
    }
  });
  const th = useMemo(() => getThemeTokens(palette), [palette]);

  // Layout & Navigation
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [page, setPage] = useState('workspace'); // workspace | changes | tokens | repos | settings
  const [settingsTab, setSettingsTab] = useState('keys');
  const [artifactOpen, setArtifactOpen] = useState(false);
  const [consoleOpen, setConsoleOpen] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState('');

  // Backend Auth & Health
  const [loading, setLoading] = useState(true);
  const [apiBanner, setApiBanner] = useState(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [tokenDraft, setTokenDraft] = useState(() => getStoredControlToken());
  const [health, setHealth] = useState(null);
  const [readyProbe, setReadyProbe] = useState(null);
  const [statusData, setStatusData] = useState(null);

  // Repositories, Runs, Batches, Config, Logs, Workflow
  const [reposMeta, setReposMeta] = useState({
    repos: [],
    lock_warning: '',
    storage_path: 'data/agent_state.db',
  });
  const [runs, setRuns] = useState([]);
  const [batches, setBatches] = useState([]);
  const [configState, setConfigState] = useState({
    env_file_present: false,
    persistence_target: '.env',
    fields: [],
    secrets_presence: {},
    unimplemented_cli_flags: [],
  });
  const [configDrafts, setConfigDrafts] = useState({});
  const [secretDrafts, setSecretDrafts] = useState({});
  const [readiness, setReadiness] = useState({ items: [], done_count: 0, total_count: 9 });
  const [logs, setLogs] = useState([]);
  const [logFilter, setLogFilter] = useState('ALL');

  // GitHub Picker & Workflow
  const [ghAccount, setGhAccount] = useState(null);
  const [ghLoading, setGhLoading] = useState(false);
  const [ghTokenInfo, setGhTokenInfo] = useState(null);
  const [workflow, setWorkflow] = useState(null);
  const [workflowDraft, setWorkflowDraft] = useState({
    utc_hour: 3,
    utc_minute: 0,
    permissions: { contents: 'write', pull_requests: 'write', issues: 'write' },
    timeout_minutes: 30,
    manual_default_dry_run: true,
    scheduled_dry_run: false,
  });
  const [workflowSyncResult, setWorkflowSyncResult] = useState(null);

  // Global Repo Selector ('all' or 'owner/repo')
  const [selectedScopeRepo, setSelectedScopeRepo] = useState('all');
  const [repoDropdownOpen, setRepoDropdownOpen] = useState(false);
  const repoDropdownRef = useRef(null);

  // Composer & Run State
  const [task, setTask] = useState('auto');
  const [dryRun, setDryRun] = useState(true);
  const [inspectOnly, setInspectOnly] = useState(false);
  const [noNotify, setNoNotify] = useState(false);
  const [maxRetries, setMaxRetries] = useState(3);
  const [scaffoldIdeas, setScaffoldIdeas] = useState(false);
  const [proposeExtractions, setProposeExtractions] = useState(false);
  const [promptNote, setPromptNote] = useState('');

  // Active Stream / Selected Run in Workspace
  const [activeRunId, setActiveRunId] = useState(null);
  const [selectedRunId, setSelectedRunId] = useState(null);
  const [nodeStates, setNodeStates] = useState({});
  const streamUnsubRef = useRef(null);

  // Modals & Toast
  const [confirmModal, setConfirmModal] = useState(null);
  const [confirmText, setConfirmText] = useState('');
  const [exportModal, setExportModal] = useState(null);
  const [toast, setToast] = useState(null);

  const showToast = useCallback((msg) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 3200);
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem('control_plane_palette', palette);
    } catch {
      // ignore storage errors
    }
  }, [palette]);

  useEffect(() => {
    const onClick = (e) => {
      if (repoDropdownRef.current && !repoDropdownRef.current.contains(e.target)) {
        setRepoDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, []);

  const appendLog = useCallback((level, mod, msg) => {
    const ts = new Date().toTimeString().split(' ')[0];
    setLogs((prev) => [
      ...prev.slice(-249),
      {
        id: `ui-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        ts,
        level,
        mod,
        msg,
      },
    ]);
  }, []);

  const syncFromConfig = useCallback((cfg) => {
    setConfigState(cfg);
    const nextDrafts = {};
    for (const f of cfg.fields || []) {
      nextDrafts[f.key] = f.value;
    }
    setConfigDrafts(nextDrafts);
    const retriesField = (cfg.fields || []).find((f) => f.key === 'AGENT_MAX_RETRIES');
    if (retriesField && typeof retriesField.value === 'number') {
      setMaxRetries(retriesField.value);
    }
  }, []);

  const syncWorkflow = useCallback((wf) => {
    setWorkflow(wf);
    setWorkflowDraft({
      utc_hour: wf.utc_hour,
      utc_minute: wf.utc_minute,
      permissions: wf.permissions || { contents: 'write', pull_requests: 'write', issues: 'write' },
      timeout_minutes: wf.timeout_minutes || 30,
      manual_default_dry_run: Boolean(wf.manual_default_dry_run),
      scheduled_dry_run: Boolean(wf.scheduled_dry_run),
    });
  }, []);

  const loadGitHubRepos = useCallback(async () => {
    setGhLoading(true);
    try {
      const data = await api.getGitHubRepos();
      setGhAccount(data);
    } catch (err) {
      setGhAccount({
        connected: false,
        error: err?.message || 'Failed to load GitHub repositories',
        repos: [],
      });
    } finally {
      setGhLoading(false);
    }
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [h, rdy] = await Promise.all([
        api.getHealth(),
        api.getHealthReady().catch(() => null),
      ]);
      setHealth(h);
      if (rdy) setReadyProbe(rdy);
      setApiBanner(null);

      const [st, rp, rn, bt, cf, rd, lg, wf, tk] = await Promise.all([
        api.getStatus(),
        api.getRepos(),
        api.getRuns(),
        api.getBatches(20).catch(() => ({ batches: [] })),
        api.getConfig(),
        api.getReadiness(),
        api.getRecentLogs(200),
        api.getWorkflow(),
        api.getGitHubTokenInfo(),
      ]);

      setAuthRequired(false);
      setStatusData(st);
      setReposMeta(rp);
      setRuns(rn);
      setBatches(bt?.batches || []);
      syncFromConfig(cf);
      setReadiness(rd);
      syncWorkflow(wf);
      setGhTokenInfo(tk);
      setLogs((prev) => {
        const merged = [...lg];
        const existingIds = new Set(merged.map((x) => x.id));
        for (const item of prev) {
          if (item.id.startsWith('ui-') && !existingIds.has(item.id)) {
            merged.push(item);
          }
        }
        return merged.slice(-250);
      });

      if (rp.repos.length > 0) {
        setSelectedScopeRepo((curr) =>
          curr === 'all' || rp.repos.some((r) => r.name === curr) ? curr : 'all'
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setApiBanner({
          tone: 'amber',
          text: 'Control plane token required. Paste X-Control-Token below to unlock API access.',
        });
      } else {
        setApiBanner({
          tone: 'rose',
          text: err?.message || 'Backend API unreachable at http://127.0.0.1:8000',
        });
      }
    } finally {
      setLoading(false);
    }
  }, [syncFromConfig, syncWorkflow]);

  useEffect(() => {
    loadAll();
    return () => {
      streamUnsubRef.current?.();
    };
  }, [loadAll]);

  useEffect(() => {
    if (page === 'repos' && ghAccount === null && !ghLoading && !apiBanner) {
      loadGitHubRepos();
    }
  }, [page, ghAccount, ghLoading, apiBanner, loadGitHubRepos]);

  useEffect(() => {
    const onKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((o) => !o);
        setCmdQuery('');
      } else if (e.key === 'Escape') {
        setCmdOpen(false);
        setConfirmModal(null);
        setExportModal(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const effectiveTargetRepo = useMemo(() => {
    if (selectedScopeRepo !== 'all') return selectedScopeRepo;
    const active = (reposMeta.repos || []).find((r) => !r.paused);
    return active?.name || reposMeta.repos?.[0]?.name || '';
  }, [selectedScopeRepo, reposMeta.repos]);

  const cliCommand = useMemo(() => {
    const parts = ['python -m src.main'];
    if (selectedScopeRepo === 'all') parts.push('--all');
    else parts.push(`--repo ${selectedScopeRepo}`);
    parts.push(`--task ${task}`);
    if (dryRun) parts.push('--dry-run');
    if (inspectOnly) parts.push('--inspect-only');
    if (noNotify) parts.push('--no-notify');
    if (scaffoldIdeas) parts.push('--scaffold-ideas');
    if (proposeExtractions) parts.push('--propose-extractions');
    if (Number(maxRetries) !== 3) parts.push(`--max-retries ${maxRetries}`);
    return parts.join(' ');
  }, [
    selectedScopeRepo,
    task,
    dryRun,
    inspectOnly,
    noNotify,
    scaffoldIdeas,
    proposeExtractions,
    maxRetries,
  ]);

  const displayedRun = useMemo(() => {
    if (!selectedRunId) return null;
    return runs.find((r) => r.id === selectedRunId) || null;
  }, [runs, selectedRunId]);

  const navigate = (nextPage, nextSettingsTab = null) => {
    setPage(nextPage);
    if (nextSettingsTab) setSettingsTab(nextSettingsTab);
    setMobileMenuOpen(false);
  };

  const handleDispatchRun = async (_unused = null, overrides = {}) => {
    if (activeRunId) return;
    const effTask = overrides.task ?? task;
    const effDryRun = overrides.dryRun ?? dryRun;
    const effInspectOnly = overrides.inspectOnly ?? inspectOnly;
    const scope = selectedScopeRepo === 'all' ? 'all' : 'repo';

    setPage('workspace');
    setArtifactOpen(false);

    try {
      const created = await api.dispatchRun({
        scope,
        repo: scope === 'repo' ? selectedScopeRepo : null,
        task: effTask,
        dry_run: effDryRun,
        inspect_only: effInspectOnly,
        no_notify: noNotify,
        max_retries: Number(maxRetries),
        scaffold_ideas: scaffoldIdeas,
        propose_extractions: proposeExtractions,
      });

      setPromptNote('');
      setActiveRunId(created.id);
      setSelectedRunId(created.id);
      setRuns((prev) => [created, ...prev.filter((r) => r.id !== created.id)]);
      setNodeStates(created.node_states || {});
      appendLog(
        'INFO',
        'api.runs',
        `Dispatched ${created.id} (${created.repo}, task=${created.task}, dry_run=${created.dry_run})`
      );

      streamUnsubRef.current?.();
      streamUnsubRef.current = subscribeRunStream(created.id, {
        onSnapshot: (snap) => {
          if (snap?.node_states) setNodeStates(snap.node_states);
        },
        onNode: (nodeEvt) => {
          setNodeStates((prev) => ({
            ...prev,
            [nodeEvt.node_id]: {
              outcome: nodeEvt.outcome,
              duration: nodeEvt.duration,
              bar_start: nodeEvt.bar_start,
              bar_width: nodeEvt.bar_width,
              payload: nodeEvt.payload,
            },
          }));
        },
        onLog: (logEvt) => {
          setLogs((prev) => [...prev.slice(-249), logEvt]);
        },
        onDone: async (doneEvt) => {
          setActiveRunId(null);
          if (doneEvt?.run) {
            setRuns((prev) => [doneEvt.run, ...prev.filter((r) => r.id !== doneEvt.run.id)]);
            setSelectedRunId(doneEvt.run.id);
            showToast(`Run finished: ${doneEvt.run.outcome_detail || doneEvt.run.status}`);
          }
          await loadAll();
        },
        onError: (err) => {
          setActiveRunId(null);
          appendLog('ERROR', 'api.stream', `Stream closed: ${err?.message || 'Unknown error'}`);
        },
      });
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.runs', `Dispatch blocked: ${err?.message || 'Request failed'}`);
      showToast(err?.message || 'Could not start run');
    }
  };

  const handleTriggerBatch = async () => {
    try {
      const reposArg = selectedScopeRepo === 'all' ? null : [selectedScopeRepo];
      const res = await api.triggerBatch({
        repos: reposArg,
        task,
        dry_run: dryRun,
        inspect_only: inspectOnly,
        resume: true,
        no_notify: noNotify,
      });
      if (res.accepted) {
        showToast(`Daily batch started (${res.dry_run ? 'Safe Preview' : 'Live PR'})`);
        appendLog('INFO', 'api.batches', 'Triggered ProductionBatchOrchestrator (--resume)');
        setTimeout(() => loadAll(), 1500);
      }
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.batches', `Batch trigger failed: ${err?.message}`);
      showToast(err?.message || 'Batch trigger rejected');
    }
  };

  const handleAbortRun = async () => {
    if (!activeRunId) return;
    try {
      await api.cancelRun(activeRunId);
      showToast('Cancellation requested');
      appendLog('WARN', 'api.runs', `Cancellation requested for ${activeRunId}.`);
    } catch (err) {
      appendLog('ERROR', 'api.runs', `Cancel failed: ${err?.message}`);
    }
  };

  const handleRunDiagnostic = async (flag) => {
    setConsoleOpen(true);
    try {
      if (flag === '--check') {
        const [h, rdy] = await Promise.all([api.getHealth(), api.getHealthReady().catch(() => null)]);
        setHealth(h);
        if (rdy) setReadyProbe(rdy);
        appendLog(
          h.docker_healthy ? 'INFO' : 'WARN',
          'api.health',
          `--check: db=${rdy?.database ?? true} (${rdy?.backend || 'sqlite-wal'}), docker=${h.docker_healthy}, repos=${h.repos_count}`
        );
        showToast(h.docker_healthy ? 'System check passed (Docker online)' : 'Check complete (Docker offline)');
      } else if (flag === '--status') {
        const st = await api.getStatus();
        setStatusData(st);
        appendLog(
          'INFO',
          'api.status',
          `--status (${st.usage_date} UTC): PRs=${st.prs_opened}/${st.max_prs}, Tokens=${st.tokens_spent}/${st.max_tokens}, Locks=${st.active_locks_count}`
        );
        showToast(`Status refreshed (${st.prs_opened}/${st.max_prs} PRs today)`);
      } else if (flag === '--audit') {
        const au = await api.getAudit();
        appendLog('INFO', 'api.audit', au.static_summary);
        appendLog('INFO', 'api.audit', `Live probes: ${JSON.stringify(au.live_probes)}`);
        showToast('Audit logged to console');
      } else if (flag === '--test-notify') {
        const res = await api.testNotification();
        appendLog('INFO', 'api.notifications', res.detail);
        showToast('Discord test notification delivered');
      }
    } catch (err) {
      appendLog('ERROR', 'api.diagnostic', `${flag} failed: ${err?.message}`);
      showToast(err?.message || `${flag} failed`);
    }
  };

  const handleAddManualRepo = async (slug) => {
    try {
      const next = await api.addRepo(slug);
      setReposMeta(next);
      showToast(`Added ${slug} to OPTED_IN_REPOS`);
      await loadAll();
      if (ghAccount?.connected) loadGitHubRepos();
      return '';
    } catch (err) {
      return err?.message || 'Failed to add repository';
    }
  };

  const repoQueueRef = useRef(Promise.resolve());
  const handleToggleOptIn = (fullName, currentlyOptedIn) => {
    const nextOptedIn = !currentlyOptedIn;
    setGhAccount((prev) =>
      prev && Array.isArray(prev.repos)
        ? {
            ...prev,
            repos: prev.repos.map((r) =>
              r.full_name.toLowerCase() === fullName.toLowerCase() ? { ...r, opted_in: nextOptedIn } : r
            ),
          }
        : prev
    );

    repoQueueRef.current = repoQueueRef.current.then(async () => {
      try {
        const latest = await api.getRepos();
        const currentNames = (latest.repos || []).map((r) => r.name);
        const exists = currentNames.some((n) => n.toLowerCase() === fullName.toLowerCase());
        const nextNames = nextOptedIn
          ? exists
            ? currentNames
            : [...currentNames, fullName]
          : currentNames.filter((n) => n.toLowerCase() !== fullName.toLowerCase());
        await api.patchConfig({ OPTED_IN_REPOS: nextNames });
        await loadAll();
        showToast(nextOptedIn ? `Added ${fullName}` : `Removed ${fullName}`);
      } catch (err) {
        setConsoleOpen(true);
        appendLog('ERROR', 'api.repos', `Allowlist update failed: ${err?.message}`);
        showToast(err?.message || 'Could not update allowlist');
      }
    });
  };

  const handleTogglePause = async (repoObj) => {
    const [owner, name] = repoObj.name.split('/');
    try {
      const next = repoObj.paused
        ? await api.unpauseRepo(owner, name)
        : await api.pauseRepo(owner, name);
      setReposMeta(next);
      showToast(repoObj.paused ? `Resumed ${repoObj.name}` : `Paused ${repoObj.name}`);
      await loadAll();
    } catch (err) {
      showToast(err?.message || 'Pause update failed');
    }
  };

  const handleToggleLock = async (repoObj) => {
    const [owner, name] = repoObj.name.split('/');
    try {
      if (repoObj.lock?.locked) {
        await api.releaseLock(owner, name);
        showToast(`Released lock for ${repoObj.name}`);
      } else {
        await api.acquireLock(owner, name);
        showToast(`Acquired lock for ${repoObj.name}`);
      }
      await loadAll();
    } catch (err) {
      showToast(err?.message || 'Lock action failed');
    }
  };

  const handlePatchConfig = async (key, value, confirmationPhrase = null) => {
    try {
      const updated = await api.patchConfig({ [key]: value }, confirmationPhrase);
      syncFromConfig(updated);
      const isSecret = updated.fields?.find((f) => f.key === key)?.is_secret;
      if (isSecret) {
        setSecretDrafts((p) => ({ ...p, [key]: '' }));
        showToast(`Saved ${key} securely`);
      } else {
        showToast(`Saved ${key}`);
      }
      await loadAll();
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.config', `Config update rejected (${key}): ${err?.message}`);
      showToast(err?.message || `Rejected ${key}`);
    }
  };

  const handleTriggerDangerToggle = (key, currentVal) => {
    if (currentVal) {
      handlePatchConfig(key, false);
      return;
    }
    setConfirmText('');
    setConfirmModal({
      key,
      phrase: key,
      title: `Enable ${key}?`,
      body:
        key === 'AUTO_MERGE_TIER_2'
          ? 'Allows automatic merging of low-risk PRs (<=120 diff lines) ONLY when required GitHub CI checks pass.'
          : 'Warning: New-repository bootstrap helper pushes directly to main.',
    });
  };

  const handleSaveWorkflow = async () => {
    try {
      const updated = await api.patchWorkflow(workflowDraft);
      syncWorkflow(updated);
      showToast(`Saved schedule (${updated.cron})`);
    } catch (err) {
      showToast(err?.message || 'Failed saving workflow');
    }
  };

  const handleSyncGitHubVars = async () => {
    try {
      const res = await api.syncWorkflowGitHub();
      setWorkflowSyncResult(res);
      showToast(res.ok ? `Synced to ${res.target_repo}` : res.error || 'Sync failed');
    } catch (err) {
      showToast(err?.message || 'Sync failed');
    }
  };

  const handleTriggerCloudRun = async () => {
    try {
      const res = await api.triggerWorkflow({
        ref: workflow?.current_branch || 'main',
        repo: selectedScopeRepo === 'all' ? null : selectedScopeRepo,
        task,
        dry_run: dryRun,
        inspect_only: inspectOnly,
        scaffold_ideas: scaffoldIdeas,
        propose_extractions: proposeExtractions,
      });
      showToast(res.detail || 'Cloud workflow dispatched');
    } catch (err) {
      showToast(err?.message || 'Cloud trigger failed');
    }
  };

  const handleDownloadReport = async (run, format) => {
    try {
      const content = await api.fetchRunReport(run.id, format);
      setExportModal({
        title: `${run.id}.${format}`,
        filename: `${run.id}.${format}`,
        content,
      });
    } catch (err) {
      showToast(err?.message || 'Failed to load report');
    }
  };

  const handleExportEnv = async () => {
    try {
      const data = await api.exportRedactedEnv();
      setExportModal({
        title: 'Redacted .env Export',
        filename: data.filename,
        content: data.content,
      });
    } catch (err) {
      showToast(err?.message || 'Failed to export .env');
    }
  };

  const handleToggleReadiness = async (item) => {
    try {
      const next = await api.patchReadiness(item.id, !item.done);
      setReadiness(next);
    } catch (err) {
      showToast(err?.message || 'Update failed');
    }
  };

  const commandItems = useMemo(
    () => [
      { id: 'n-work', group: 'Pages', label: 'Run Agent (Workspace)', action: () => navigate('workspace') },
      { id: 'n-hist', group: 'Pages', label: 'Changes & Batch History', action: () => navigate('changes') },
      { id: 'n-usage', group: 'Pages', label: 'Usage & Budgets', action: () => navigate('tokens') },
      { id: 'n-repos', group: 'Pages', label: 'Repositories & GitHub Picker', action: () => navigate('repos') },
      { id: 'n-keys', group: 'Settings', label: 'Keys & Connections (GitHub / Gemini)', action: () => navigate('settings', 'keys') },
      { id: 'n-sched', group: 'Settings', label: '24/7 Daily Schedule & Cloud Cron', action: () => navigate('settings', 'schedule') },
      { id: 'a-dry', group: 'Actions', label: 'Run Safe Dry-Run Preview', action: () => handleDispatchRun(null, { task: 'auto', dryRun: true, inspectOnly: false }) },
      { id: 'a-insp', group: 'Actions', label: 'Run Read-Only Inspect', action: () => handleDispatchRun(null, { task: 'auto', dryRun: true, inspectOnly: true }) },
      { id: 'a-batch', group: 'Actions', label: 'Trigger Daily Batch (--resume)', action: handleTriggerBatch },
      { id: 'd-chk', group: 'Diagnostics', label: 'System Health Check (--check)', action: () => handleRunDiagnostic('--check') },
      { id: 'd-log', group: 'Diagnostics', label: 'Toggle Live Console', action: () => setConsoleOpen((o) => !o) },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [selectedScopeRepo, dryRun, inspectOnly, task]
  );

  const prsUsed = statusData?.prs_opened ?? 0;
  const maxPrs = statusData?.max_prs ?? health?.budgets?.max_prs ?? 3;
  const tokensUsed = statusData?.tokens_spent ?? 0;
  const maxTokens = statusData?.max_tokens ?? health?.budgets?.max_tokens ?? 150000;
  const reposList = reposMeta?.repos || [];

  return (
    <div className={`h-screen w-screen overflow-hidden flex ${th.canvas} ${th.text} antialiased`}>
      {/* Desktop Left Sidebar */}
      {sidebarOpen && (
        <aside className={`hidden lg:block w-[264px] shrink-0 border-r ${th.border}`}>
          <Sidebar
            th={th}
            page={page}
            setPage={setPage}
            runs={runs}
            activeRunId={activeRunId}
            selectedRunId={selectedRunId}
            setSelectedRunId={setSelectedRunId}
            setArtifactOpen={setArtifactOpen}
            setSidebarOpen={setSidebarOpen}
            setMobileMenuOpen={setMobileMenuOpen}
            health={health}
            statusData={statusData}
            consoleOpen={consoleOpen}
            setConsoleOpen={setConsoleOpen}
            onNewRun={() => {
              setPage('workspace');
              setSelectedRunId(null);
              setArtifactOpen(false);
            }}
          />
        </aside>
      )}

      {/* Mobile Sidebar Drawer */}
      {mobileMenuOpen && (
        <div onClick={() => setMobileMenuOpen(false)} className="fixed inset-0 z-50 bg-black/60 lg:hidden flex">
          <div onClick={(e) => e.stopPropagation()} className={`w-[272px] h-full border-r ${th.border}`}>
            <Sidebar
              th={th}
              page={page}
              setPage={setPage}
              runs={runs}
              activeRunId={activeRunId}
              selectedRunId={selectedRunId}
              setSelectedRunId={setSelectedRunId}
              setArtifactOpen={setArtifactOpen}
              setSidebarOpen={setSidebarOpen}
              setMobileMenuOpen={setMobileMenuOpen}
              health={health}
              statusData={statusData}
              consoleOpen={consoleOpen}
              setConsoleOpen={setConsoleOpen}
              onNewRun={() => {
                setPage('workspace');
                setSelectedRunId(null);
                setArtifactOpen(false);
              }}
            />
          </div>
        </div>
      )}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0 h-full">
        {/* Top Bar (54px) */}
        <header className={`h-[54px] shrink-0 px-3 sm:px-5 flex items-center justify-between gap-2 border-b ${th.border} ${th.canvas}`}>
          <div className="flex items-center gap-2 min-w-0">
            <button
              onClick={() => setMobileMenuOpen(true)}
              className={`lg:hidden p-2 rounded-lg ${th.text2} ${th.hover}`}
              aria-label="Open menu"
            >
              <Menu size={17} />
            </button>
            {!sidebarOpen && (
              <button
                onClick={() => setSidebarOpen(true)}
                className={`hidden lg:flex p-2 rounded-lg ${th.text2} ${th.hover}`}
                title="Expand sidebar"
              >
                <PanelLeftOpen size={17} />
              </button>
            )}

            {/* Model-Picker Style Repository Selector */}
            <div className="relative" ref={repoDropdownRef}>
              <button
                onClick={() => setRepoDropdownOpen((o) => !o)}
                className={`h-9 px-3 rounded-xl flex items-center gap-2 text-[13.5px] font-medium transition-colors ${th.hover}`}
              >
                <span className="truncate max-w-[180px] sm:max-w-[300px]">
                  {selectedScopeRepo === 'all'
                    ? `All Opted-in Repos (${reposList.length})`
                    : selectedScopeRepo}
                </span>
                <ChevronDown size={14} className={th.text3} />
              </button>

              {repoDropdownOpen && (
                <div className={`absolute left-0 top-11 w-[330px] max-w-[90vw] rounded-2xl border ${th.border} ${th.elevated} shadow-2xl overflow-hidden z-40`}>
                  <div className="p-1.5 space-y-0.5 max-h-80 overflow-y-auto custom-scroll">
                    <button
                      onClick={() => {
                        setSelectedScopeRepo('all');
                        setRepoDropdownOpen(false);
                      }}
                      className={`w-full text-left px-3 py-2.5 rounded-xl flex items-center justify-between text-[13px] ${
                        selectedScopeRepo === 'all' ? th.elevated2 : th.hover
                      }`}
                    >
                      <div className="flex items-center gap-2.5">
                        <Layers size={14} className={th.accentText} />
                        <span className="font-medium">All Opted-in Repos ({reposList.length})</span>
                      </div>
                      {selectedScopeRepo === 'all' && <Check size={14} className={th.accentText} />}
                    </button>

                    {reposList.length > 0 && <div className={`my-1 border-t ${th.border}`} />}

                    {reposList.map((r) => (
                      <button
                        key={r.id}
                        onClick={() => {
                          setSelectedScopeRepo(r.name);
                          setRepoDropdownOpen(false);
                        }}
                        className={`w-full text-left px-3 py-2.5 rounded-xl flex items-center justify-between gap-2 ${
                          selectedScopeRepo === r.name ? th.elevated2 : th.hover
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="font-mono-tech text-[12.5px] font-medium truncate">{r.name}</div>
                          <div className={`text-[11px] ${th.text3} mt-0.5`}>
                            {r.paused ? 'Paused' : 'Active'} · {r.status}
                          </div>
                        </div>
                        {selectedScopeRepo === r.name && (
                          <Check size={14} className={`${th.accentText} shrink-0`} />
                        )}
                      </button>
                    ))}
                  </div>
                  <div className={`p-1.5 border-t ${th.border}`}>
                    <button
                      onClick={() => {
                        setRepoDropdownOpen(false);
                        navigate('repos');
                      }}
                      className={`w-full text-left px-3 py-2 rounded-xl text-[12.5px] ${th.text2} ${th.hover} flex items-center justify-between`}
                    >
                      <span>Pick or add repositories</span>
                      <span>→</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Right: Usage Pill, Safe Preview Badge, Refresh, 2-Dot Dark Switcher */}
          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={() => navigate('tokens')}
              className={`hidden md:flex items-center gap-1.5 h-8 px-3 rounded-full border ${th.border} ${th.elevated} ${th.hover} font-mono-tech text-[11.5px] ${th.text2} transition-colors`}
              title="View daily budgets and per-repo usage"
            >
              <span>{prsUsed}/{maxPrs} PRs</span>
              <span className={th.text3}>·</span>
              <span>
                {(tokensUsed / 1000).toFixed(1)}k/{Math.round(maxTokens / 1000)}k
              </span>
            </button>

            <button
              onClick={() => setDryRun((v) => !v)}
              className={`hidden sm:inline-flex items-center gap-1.5 h-8 px-3 rounded-full border text-[11.5px] font-medium transition-colors ${
                dryRun
                  ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20'
                  : 'bg-amber-500/15 text-amber-300 border-amber-500/25'
              }`}
              title="Click to toggle Safe Preview vs Live PR Mode"
            >
              <ShieldCheck size={13} />
              <span>{dryRun ? 'Dry Run Safe' : 'Live PR Mode'}</span>
            </button>

            <button
              onClick={loadAll}
              disabled={loading}
              className={`h-8 w-8 rounded-full border ${th.border} ${th.elevated} ${th.hover} flex items-center justify-center`}
              title="Refresh backend state"
            >
              <RefreshCw size={13} className={loading ? 'animate-spin' : th.text2} />
            </button>

            {/* 2-Dot Dark Palette Switcher */}
            <div
              className={`h-8 px-1.5 rounded-full border ${th.border} ${th.elevated} flex items-center gap-1`}
              title="Switch Dark Palette (Warm Charcoal / Midnight Slate)"
            >
              <button
                onClick={() => setPalette('charcoal')}
                className={`w-5 h-5 rounded-full flex items-center justify-center transition-all ${
                  palette === 'charcoal' ? 'ring-1 ring-[#D97757] bg-[#212120]' : 'opacity-50 hover:opacity-90'
                }`}
                title="Warm Charcoal"
              >
                <span className="w-2.5 h-2.5 rounded-full bg-[#D97757]" />
              </button>
              <button
                onClick={() => setPalette('midnight')}
                className={`w-5 h-5 rounded-full flex items-center justify-center transition-all ${
                  palette === 'midnight' ? 'ring-1 ring-[#A8C7FA] bg-[#121315]' : 'opacity-50 hover:opacity-90'
                }`}
                title="Midnight Slate"
              >
                <span className="w-2.5 h-2.5 rounded-full bg-[#A8C7FA]" />
              </button>
            </div>
          </div>
        </header>

        {/* Auth Unlock or Unreachable API Banner */}
        {authRequired ? (
          <AuthUnlockOverlay
            th={th}
            tokenDraft={tokenDraft}
            setTokenDraft={setTokenDraft}
            onUnlock={() => {
              setStoredControlToken(tokenDraft);
              loadAll();
            }}
          />
        ) : (
          apiBanner && (
            <div className="mx-4 sm:mx-6 mt-3 rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 flex items-center justify-between gap-3 text-[13px] text-rose-200">
              <span className="flex items-center gap-2">
                <AlertTriangle size={15} className="text-rose-400 shrink-0" />
                {apiBanner.text}
              </span>
              <button
                onClick={loadAll}
                className="h-7 px-3 rounded-lg bg-white/10 hover:bg-white/15 text-[12px] font-medium shrink-0"
              >
                Retry
              </button>
            </div>
          )
        )}

        {/* Active Page Body */}
        <div className="flex-1 min-h-0 flex overflow-hidden">
          {page === 'workspace' && (
            <WorkspaceView
              th={th}
              health={health}
              reposMeta={reposMeta}
              selectedScopeRepo={selectedScopeRepo}
              effectiveTargetRepo={effectiveTargetRepo}
              activeRunId={activeRunId}
              displayedRun={displayedRun}
              nodeStates={nodeStates}
              task={task}
              setTask={setTask}
              dryRun={dryRun}
              setDryRun={setDryRun}
              inspectOnly={inspectOnly}
              setInspectOnly={setInspectOnly}
              noNotify={noNotify}
              setNoNotify={setNoNotify}
              maxRetries={maxRetries}
              setMaxRetries={setMaxRetries}
              scaffoldIdeas={scaffoldIdeas}
              setScaffoldIdeas={setScaffoldIdeas}
              proposeExtractions={proposeExtractions}
              setProposeExtractions={setProposeExtractions}
              promptNote={promptNote}
              setPromptNote={setPromptNote}
              cliCommand={cliCommand}
              onDispatchRun={handleDispatchRun}
              onTriggerBatch={handleTriggerBatch}
              onAbortRun={handleAbortRun}
              onDownloadReport={handleDownloadReport}
              onNavigate={navigate}
              onRunCheck={() => handleRunDiagnostic('--check')}
              showToast={showToast}
              artifactOpen={artifactOpen}
              setArtifactOpen={setArtifactOpen}
            />
          )}

          {page === 'changes' && (
            <ChangesView
              th={th}
              runs={runs}
              batches={batches}
              selectedScopeRepo={selectedScopeRepo}
              onOpenInWorkspace={(runId) => {
                setSelectedRunId(runId);
                setPage('workspace');
                setArtifactOpen(true);
              }}
              onDownloadReport={handleDownloadReport}
            />
          )}

          {page === 'tokens' && (
            <UsageView th={th} health={health} statusData={statusData} runs={runs} />
          )}

          {page === 'repos' && (
            <ReposView
              th={th}
              reposMeta={reposMeta}
              ghAccount={ghAccount}
              ghLoading={ghLoading}
              onLoadGitHubRepos={loadGitHubRepos}
              onToggleOptIn={handleToggleOptIn}
              onAddManualRepo={handleAddManualRepo}
              onTogglePause={handleTogglePause}
              onToggleLock={handleToggleLock}
              onSelectAndRun={(repoName) => {
                setSelectedScopeRepo(repoName);
                setSelectedRunId(null);
                setArtifactOpen(false);
                setPage('workspace');
              }}
            />
          )}

          {page === 'settings' && (
            <SettingsView
              th={th}
              palette={palette}
              setPalette={setPalette}
              settingsTab={settingsTab}
              setSettingsTab={setSettingsTab}
              health={health}
              readyProbe={readyProbe}
              statusData={statusData}
              configState={configState}
              configDrafts={configDrafts}
              setConfigDrafts={setConfigDrafts}
              secretDrafts={secretDrafts}
              setSecretDrafts={setSecretDrafts}
              onPatchConfig={handlePatchConfig}
              onTriggerDangerToggle={handleTriggerDangerToggle}
              onRunDiagnostic={handleRunDiagnostic}
              onExportEnv={handleExportEnv}
              readiness={readiness}
              onToggleReadiness={handleToggleReadiness}
              workflow={workflow}
              workflowDraft={workflowDraft}
              setWorkflowDraft={setWorkflowDraft}
              onSaveWorkflow={handleSaveWorkflow}
              onSyncGitHubVars={handleSyncGitHubVars}
              onTriggerCloudRun={handleTriggerCloudRun}
              workflowSyncResult={workflowSyncResult}
              ghTokenInfo={ghTokenInfo}
            />
          )}
        </div>

        {/* Toggleable Live Console Drawer */}
        <LiveConsoleDrawer
          th={th}
          open={consoleOpen}
          onClose={() => setConsoleOpen(false)}
          logs={logs}
          filter={logFilter}
          setFilter={setLogFilter}
        />
      </div>

      {/* Modals */}
      <DangerConfirmModal
        th={th}
        modal={confirmModal}
        confirmText={confirmText}
        setConfirmText={setConfirmText}
        onClose={() => setConfirmModal(null)}
        onConfirm={async () => {
          const target = confirmModal;
          setConfirmModal(null);
          await handlePatchConfig(target.key, true, confirmText);
        }}
      />

      <ExportPreviewModal
        th={th}
        modal={exportModal}
        onClose={() => setExportModal(null)}
        showToast={showToast}
      />

      <CommandPaletteModal
        th={th}
        open={cmdOpen}
        query={cmdQuery}
        setQuery={setCmdQuery}
        items={commandItems}
        onClose={() => setCmdOpen(false)}
      />

      {/* Toast Feedback */}
      {toast && (
        <div className={`fixed bottom-5 right-5 z-50 px-4 py-2.5 rounded-xl border ${th.border} ${th.elevated2} shadow-xl text-[12.5px] font-medium`}>
          {toast}
        </div>
      )}
    </div>
  );
}
