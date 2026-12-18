import React, { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import {
  Activity,
  GitBranch,
  GitPullRequest,
  Shield,
  Sliders,
  Terminal,
  Play,
  Square,
  Copy,
  Check,
  Search,
  Sun,
  Moon,
  ChevronDown,
  ChevronUp,
  PanelRight,
  Lock,
  Unlock,
  Plus,
  Download,
  X,
  Command,
  AlertTriangle,
  RefreshCw,
} from 'lucide-react';
import {
  api,
  ApiError,
  getStoredControlToken,
  setStoredControlToken,
  subscribeRunStream,
} from './api/client';

const LANGGRAPH_NODES = [
  {
    id: 'inspect_repository',
    step: '01',
    module: 'src/agent/inspector.py',
    summary: 'Allowlist, <=10 commits, ai-ready issues, stack detect, OSV, bounded snapshot',
    barStart: 0,
  },
  {
    id: 'plan_task',
    step: '02',
    module: 'src/agent/nodes.py',
    summary: 'Gemini structured MaintenancePlan (temperature unset, response.text)',
    barStart: 14,
  },
  {
    id: 'prepare_branch',
    step: '03',
    module: 'src/github_tools/git_ops.py',
    summary: 'Create unique ai/<task>-YYYY-MM-DD from default branch; block protected',
    barStart: 32,
  },
  {
    id: 'generate_changes',
    step: '04',
    module: 'src/agent/nodes.py',
    summary: 'Structured full-file edits (<=8 edits cap), safe canonical path validator',
    barStart: 37,
  },
  {
    id: 'verify_sandbox',
    step: '05',
    module: 'src/sandbox/runner.py',
    summary: 'Docker --network none, RO root/workspace, UID 65534, mem/CPU/PIDs caps',
    barStart: 61,
  },
  {
    id: 'scan_secrets',
    step: '06',
    module: 'src/guards/secret_scanner.py',
    summary: 'Deterministic regex + disallowed .env* scan; reset tree on hit',
    barStart: 87,
  },
  {
    id: 'publish_or_stop',
    step: '07',
    module: 'src/github_tools/client.py',
    summary: 'Suppress in --dry-run; else tier classify, atomic PR reserve, push & PR',
    barStart: 91,
  },
  {
    id: 'report_run',
    step: '08',
    module: 'src/notifications/',
    summary: 'Per-repo result, Discord webhook, Markdown / JSON run artifacts',
    barStart: 97,
  },
];

function emptyNodeStates() {
  return LANGGRAPH_NODES.reduce((acc, n) => {
    acc[n.id] = {
      outcome: 'IDLE',
      duration: '—',
      bar_start: n.barStart,
      bar_width: 0,
      payload: { node: n.id, module: n.module, status: 'awaiting_dispatch' },
    };
    return acc;
  }, {});
}

function nowTs() {
  return new Date().toTimeString().split(' ')[0];
}

function utcHourMinToLocalString(utcHour, utcMinute) {
  const d = new Date();
  d.setUTCHours(utcHour, utcMinute, 0, 0);
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return `${hh}:${mm}`;
}

function localTimeStringToUtc(localHHMM) {
  const [hStr, mStr] = (localHHMM || '03:00').split(':');
  const h = Number(hStr);
  const m = Number(mStr);
  if (Number.isNaN(h) || Number.isNaN(m)) return { utcHour: 3, utcMinute: 0 };
  const d = new Date();
  d.setHours(h, m, 0, 0);
  return { utcHour: d.getUTCHours(), utcMinute: d.getUTCMinutes() };
}

export default function AgentControlPlane() {
  const [dark, setDark] = useState(() => {
    try {
      const saved = window.localStorage.getItem('control_plane_theme');
      return saved ? saved === 'dark' : true;
    } catch {
      return true;
    }
  });
  const [activeView, setActiveView] = useState('execution');
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [consoleOpen, setConsoleOpen] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState('');

  // Backend connection & auth state
  const [loading, setLoading] = useState(true);
  const [apiBanner, setApiBanner] = useState(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [tokenDraft, setTokenDraft] = useState(() => getStoredControlToken());

  // Live backend data
  const [health, setHealth] = useState(null);
  const [statusData, setStatusData] = useState(null);
  const [reposMeta, setReposMeta] = useState({
    repos: [],
    lock_warning: '',
    storage_path: 'data/agent_state.db',
  });
  const [runs, setRuns] = useState([]);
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

  // GitHub account discovery & workflow schedule/permissions
  const [ghAccount, setGhAccount] = useState(null);
  const [ghLoading, setGhLoading] = useState(false);
  const [ghSearch, setGhSearch] = useState('');
  const [ghFilter, setGhFilter] = useState('all'); // all | selected | private | public | hide_forks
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
  const [safetyTab, setSafetyTab] = useState('permissions'); // permissions | schedule | readiness

  // Execution Dispatcher state (defaults --dry-run enabled)
  const [scope, setScope] = useState('repo');
  const [targetRepo, setTargetRepo] = useState('');
  const [task, setTask] = useState('auto');
  const [maxRetries, setMaxRetries] = useState(3);
  const [dryRun, setDryRun] = useState(true);
  const [inspectOnly, setInspectOnly] = useState(false);
  const [noNotify, setNoNotify] = useState(false);
  const [scaffoldIdeas, setScaffoldIdeas] = useState(false);
  const [proposeExtractions, setProposeExtractions] = useState(false);

  // Live Waterfall state
  const [activeRunId, setActiveRunId] = useState(null);
  const [selectedNodeId, setSelectedNodeId] = useState('inspect_repository');
  const [nodeStates, setNodeStates] = useState(emptyNodeStates);
  const streamUnsubRef = useRef(null);

  // Sub-view selection states
  const [selectedRepoId, setSelectedRepoId] = useState('');
  const [newRepoInput, setNewRepoInput] = useState('');
  const [newRepoErr, setNewRepoErr] = useState('');
  const [selectedRunId, setSelectedRunId] = useState('');
  const [selectedDiffFileIdx, setSelectedDiffFileIdx] = useState(0);
  const [configTab, setConfigTab] = useState('core');

  // Modals & micro-feedback
  const [confirmModal, setConfirmModal] = useState(null);
  const [confirmText, setConfirmText] = useState('');
  const [exportModal, setExportModal] = useState(null);
  const [copiedId, setCopiedId] = useState(null);

  useEffect(() => {
    try {
      window.localStorage.setItem('control_plane_theme', dark ? 'dark' : 'light');
    } catch {
      // ignore storage errors
    }
  }, [dark]);

  const appendLog = useCallback((level, mod, msg) => {
    setLogs((prev) => [
      ...prev.slice(-249),
      {
        id: `ui-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        ts: nowTs(),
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
      setGhAccount({ connected: false, error: err?.message || 'Failed to load GitHub repos', repos: [] });
    } finally {
      setGhLoading(false);
    }
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const h = await api.getHealth();
      setHealth(h);
      setApiBanner(null);

      const [st, rp, rn, cf, rd, lg, wf, tk] = await Promise.all([
        api.getStatus(),
        api.getRepos(),
        api.getRuns(),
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
        setTargetRepo((curr) =>
          rp.repos.some((r) => r.name === curr) ? curr : rp.repos[0].name
        );
        setSelectedRepoId((curr) =>
          rp.repos.some((r) => r.id === curr) ? curr : rp.repos[0].id
        );
      } else {
        setTargetRepo('');
        setSelectedRepoId('');
      }

      if (rn.length > 0) {
        setSelectedRunId((curr) => (rn.some((r) => r.id === curr) ? curr : rn[0].id));
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true);
        setApiBanner({
          tone: 'amber',
          text: 'Control plane token required. Enter X-Control-Token to unlock local API endpoints.',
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

  // Auto-load GitHub account repos when visiting Repositories view for the first time
  useEffect(() => {
    if (activeView === 'repos' && ghAccount === null && !ghLoading && !apiBanner) {
      loadGitHubRepos();
    }
  }, [activeView, ghAccount, ghLoading, apiBanner, loadGitHubRepos]);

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

  const copyToClipboard = (text, id) => {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 1600);
  };

  const configuredRetries = useMemo(() => {
    const f = configState.fields.find((item) => item.key === 'AGENT_MAX_RETRIES');
    return f ? Number(f.value) : 3;
  }, [configState.fields]);

  const geminiKeySummary = useMemo(() => {
    const keys = [
      'GEMINI_API_KEY',
      'GEMINI_API_KEY_BACKUP_1',
      'GEMINI_API_KEY_BACKUP_2',
      'GEMINI_API_KEY_BACKUP_3',
      'GEMINI_API_KEY_BACKUP_4',
    ];
    const configured = keys.filter((k) => Boolean(configState.secrets_presence?.[k])).length;
    return { configured, total: keys.length };
  }, [configState.secrets_presence]);

  const cliCommand = useMemo(() => {
    const parts = ['python -m src.main'];
    if (scope === 'all') parts.push('--all');
    else parts.push(`--repo ${targetRepo || '<owner/repo>'}`);
    parts.push(`--task ${task}`);
    if (dryRun) parts.push('--dry-run');
    if (inspectOnly) parts.push('--inspect-only');
    if (noNotify) parts.push('--no-notify');
    if (scaffoldIdeas) parts.push('--scaffold-ideas');
    if (proposeExtractions) parts.push('--propose-extractions');
    if (Number(maxRetries) !== configuredRetries) {
      parts.push(`--max-retries ${maxRetries}`);
    }
    return parts.join(' ');
  }, [scope, targetRepo, task, dryRun, inspectOnly, noNotify, scaffoldIdeas, proposeExtractions, maxRetries, configuredRetries]);

  const runDiagnostic = async (flag) => {
    setConsoleOpen(true);
    try {
      if (flag === '--check') {
        const h = await api.getHealth();
        setHealth(h);
        appendLog(
          h.docker_healthy ? 'INFO' : 'ERROR',
          'api.health',
          `--check: env=${h.app_env}, env_file=${h.env_file_present}, repos=${h.repos_count}, paused=${h.paused_count}, docker_healthy=${h.docker_healthy}${h.docker_error ? ` (${h.docker_error})` : ''}`
        );
      } else if (flag === '--status') {
        const st = await api.getStatus();
        setStatusData(st);
        appendLog(
          'INFO',
          'api.status',
          `--status (${st.usage_date} UTC): PRs=${st.prs_opened}/${st.max_prs}, Tokens=${st.tokens_spent}/${st.max_tokens}, Repos=${st.repos_created}/${st.max_repos}, ActiveLocks=${st.active_locks_count}`
        );
      } else if (flag === '--audit') {
        const au = await api.getAudit();
        appendLog('INFO', 'api.audit', `${au.static_label}: ${au.static_summary}`);
        appendLog(
          'INFO',
          'api.audit',
          `Live probes: ${JSON.stringify(au.live_probes)} | Unimplemented flags: ${au.unimplemented_cli_flags.map((f) => f.flag).join(', ')}`
        );
      } else if (flag === '--test-notify') {
        const res = await api.testNotification();
        appendLog('INFO', 'api.notifications', `--test-notify: ${res.detail}`);
      }
    } catch (err) {
      appendLog('ERROR', 'api.diagnostic', `${flag} failed: ${err?.message || 'Request error'}`);
    }
  };

  const dispatchRun = async (overrideRepo = null, overrideOpts = null) => {
    if (activeRunId) return;
    const effScope = overrideRepo ? 'repo' : scope;
    const effRepo = overrideRepo || targetRepo;
    const effDryRun = overrideOpts?.dryRun !== undefined ? overrideOpts.dryRun : dryRun;
    const effInspectOnly = overrideOpts?.inspectOnly !== undefined ? overrideOpts.inspectOnly : inspectOnly;
    const effNoNotify = overrideOpts?.noNotify !== undefined ? overrideOpts.noNotify : noNotify;

    setConsoleOpen(true);
    setActiveView('execution');

    try {
      const created = await api.dispatchRun({
        scope: effScope,
        repo: effScope === 'repo' ? effRepo : null,
        task,
        dry_run: effDryRun,
        inspect_only: effInspectOnly,
        no_notify: effNoNotify,
        max_retries: Number(maxRetries),
        scaffold_ideas: scaffoldIdeas,
        propose_extractions: proposeExtractions,
      });

      setActiveRunId(created.id);
      setNodeStates(created.node_states || emptyNodeStates());
      setSelectedNodeId('inspect_repository');
      appendLog(
        'INFO',
        'api.runs',
        `Dispatched ${created.id} (${created.repo}, task=${created.task}, dry_run=${created.dry_run}, inspect_only=${created.inspect_only})`
      );

      streamUnsubRef.current?.();
      streamUnsubRef.current = subscribeRunStream(created.id, {
        onSnapshot: (snap) => {
          if (snap?.node_states) setNodeStates(snap.node_states);
        },
        onNode: (nodeEvt) => {
          setSelectedNodeId(nodeEvt.node_id);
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
            setSelectedDiffFileIdx(0);
          }
          await loadAll();
        },
        onError: (err) => {
          setActiveRunId(null);
          appendLog('ERROR', 'api.stream', `Stream closed: ${err?.message || 'Unknown error'}`);
        },
      });
    } catch (err) {
      appendLog('ERROR', 'api.runs', `Dispatch blocked: ${err?.message || 'Request failed'}`);
    }
  };

  const abortActiveRun = async () => {
    if (!activeRunId) return;
    try {
      await api.cancelRun(activeRunId);
      appendLog('WARN', 'api.runs', `Cancellation requested for ${activeRunId}.`);
    } catch (err) {
      appendLog('ERROR', 'api.runs', `Cancel failed: ${err?.message || 'Request failed'}`);
    }
  };

  const handleAddRepo = async (e) => {
    e.preventDefault();
    const val = newRepoInput.trim();
    if (!/^[a-zA-Z0-9_.-]+\/[a-zA-Z0-9_.-]+$/.test(val)) {
      setNewRepoErr('Invalid format. Expected owner/repo');
      return;
    }
    try {
      const next = await api.addRepo(val);
      setReposMeta(next);
      setNewRepoInput('');
      setNewRepoErr('');
      appendLog('INFO', 'api.repos', `Added ${val} to OPTED_IN_REPOS.`);
      await loadAll();
      if (ghAccount?.connected) loadGitHubRepos();
    } catch (err) {
      setNewRepoErr(err?.message || 'Failed to add repository');
    }
  };

  const repoQueueRef = useRef(Promise.resolve());

  const toggleOptInRepo = (fullName, currentlyOptedIn) => {
    const nextOptedIn = !currentlyOptedIn;

    // Optimistic UI update on both the GitHub account list and the active allowlist
    setGhAccount((prev) => {
      if (!prev || !Array.isArray(prev.repos)) return prev;
      return {
        ...prev,
        repos: prev.repos.map((r) =>
          r.full_name.toLowerCase() === fullName.toLowerCase()
            ? { ...r, opted_in: nextOptedIn }
            : r
        ),
      };
    });

    setReposMeta((prev) => {
      const current = prev.repos || [];
      const exists = current.some((r) => r.name.toLowerCase() === fullName.toLowerCase());
      let nextRepos = current;
      if (nextOptedIn && !exists) {
        nextRepos = [
          ...current,
          {
            id: `repo-opt-${fullName}`,
            name: fullName,
            rotation_index: current.length + 1,
            paused: false,
            lock: { locked: false },
            latest_run: null,
            status: 'Pending sync',
            notes: 'Saving to OPTED_IN_REPOS...',
          },
        ];
      } else if (!nextOptedIn && exists) {
        nextRepos = current.filter((r) => r.name.toLowerCase() !== fullName.toLowerCase());
      }
      return { ...prev, repos: nextRepos };
    });

    // Serialize backend PATCH calls so rapid multi-repo clicks never race
    repoQueueRef.current = repoQueueRef.current.then(async () => {
      try {
        const latest = await api.getRepos();
        const currentNames = (latest.repos || []).map((r) => r.name);
        const alreadyIn = currentNames.some(
          (n) => n.toLowerCase() === fullName.toLowerCase()
        );
        const nextNames = nextOptedIn
          ? alreadyIn
            ? currentNames
            : [...currentNames, fullName]
          : currentNames.filter((n) => n.toLowerCase() !== fullName.toLowerCase());

        await api.patchConfig({ OPTED_IN_REPOS: nextNames });
        const [refreshedRepos, refreshedHealth] = await Promise.all([
          api.getRepos(),
          api.getHealth(),
        ]);
        setReposMeta(refreshedRepos);
        setHealth(refreshedHealth);
        const optedSet = new Set((refreshedRepos.repos || []).map((r) => r.name.toLowerCase()));
        setGhAccount((prev) => {
          if (!prev || !Array.isArray(prev.repos)) return prev;
          return {
            ...prev,
            repos: prev.repos.map((r) => ({
              ...r,
              opted_in: optedSet.has(r.full_name.toLowerCase()),
            })),
          };
        });
        appendLog(
          'INFO',
          'api.repos',
          `${nextOptedIn ? 'Added' : 'Removed'} ${fullName} ${nextOptedIn ? 'to' : 'from'} OPTED_IN_REPOS.`
        );
      } catch (err) {
        setConsoleOpen(true);
        appendLog('ERROR', 'api.repos', `Allowlist update failed: ${err?.message}`);
        // Revert cleanly from backend state
        try {
          const fallback = await api.getRepos();
          setReposMeta(fallback);
          const optedSet = new Set((fallback.repos || []).map((r) => r.name.toLowerCase()));
          setGhAccount((prev) =>
            prev && Array.isArray(prev.repos)
              ? {
                  ...prev,
                  repos: prev.repos.map((r) => ({
                    ...r,
                    opted_in: optedSet.has(r.full_name.toLowerCase()),
                  })),
                }
              : prev
          );
        } catch {
          // ignore
        }
      }
    });
  };

  const togglePauseRepo = async (repoObj) => {
    const [owner, name] = repoObj.name.split('/');
    try {
      const next = repoObj.paused
        ? await api.unpauseRepo(owner, name)
        : await api.pauseRepo(owner, name);
      setReposMeta(next);
      appendLog('INFO', 'api.repos', `${repoObj.paused ? 'Removed' : 'Added'} ${repoObj.name} ${repoObj.paused ? 'from' : 'to'} PAUSED_REPOS.`);
      await loadAll();
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.repos', `Pause update failed: ${err?.message}`);
    }
  };

  const toggleLockRepo = async (repoObj) => {
    const [owner, name] = repoObj.name.split('/');
    try {
      if (repoObj.lock?.locked) {
        await api.releaseLock(owner, name);
        appendLog('INFO', 'api.locks', `Released SQLite lock for ${repoObj.name}.`);
      } else {
        await api.acquireLock(owner, name);
        appendLog('INFO', 'api.locks', `Acquired SQLite lock for ${repoObj.name} (2h TTL).`);
      }
      await loadAll();
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.locks', `Lock operation failed: ${err?.message}`);
    }
  };

  const patchSingleConfig = async (key, value, confirmationPhrase = null) => {
    try {
      const updated = await api.patchConfig({ [key]: value }, confirmationPhrase);
      syncFromConfig(updated);
      const isSecret = updated.fields?.find((f) => f.key === key)?.is_secret;
      appendLog(
        'INFO',
        'api.config',
        isSecret
          ? `Updated secret ${key} in .env ([REDACTED])`
          : `Updated ${key}=${typeof value === 'string' ? value : JSON.stringify(value)}`
      );
      if (isSecret) {
        setSecretDrafts((p) => ({ ...p, [key]: '' }));
      }
      await loadAll();
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.config', `Config update rejected (${key}): ${err?.message}`);
      const currentField = configState.fields.find((f) => f.key === key);
      if (currentField && !currentField.is_secret) {
        setConfigDrafts((p) => ({ ...p, [key]: currentField.value }));
      }
    }
  };

  const triggerDangerToggle = (key, currentVal) => {
    if (currentVal) {
      patchSingleConfig(key, false);
      return;
    }
    setConfirmText('');
    setConfirmModal({
      key,
      phrase: key,
      title: `Enable ${key}`,
      body:
        key === 'AUTO_MERGE_TIER_2'
          ? 'Enables Tier 2 auto-merge for low-risk PRs (<=120 diff lines) ONLY when required GitHub CI checks are configured and passing. Blind merges remain blocked.'
          : 'P0 #1 WARNING: The new-repository bootstrap helper initializes and pushes directly to `main`, conflicting with the strict "never push protected branches" invariant.',
    });
  };

  const saveWorkflowSchedule = async () => {
    try {
      const updated = await api.patchWorkflow(workflowDraft);
      syncWorkflow(updated);
      setConsoleOpen(true);
      appendLog(
        'INFO',
        'api.workflow',
        `Saved .github/workflows/agent_cron.yml (cron="${updated.cron}", scheduled_dry_run=${updated.scheduled_dry_run}, permissions=${JSON.stringify(updated.permissions)})`
      );
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.workflow', `Workflow save failed: ${err?.message}`);
    }
  };

  const syncToGitHubVars = async () => {
    setConsoleOpen(true);
    try {
      const res = await api.syncWorkflowGitHub();
      setWorkflowSyncResult(res);
      appendLog(
        res.ok ? 'INFO' : 'WARN',
        'api.workflow',
        res.ok
          ? `Synced ${res.results.length} Actions variables to ${res.target_repo}.`
          : `GitHub variable sync partial/failed: ${res.error}`
      );
    } catch (err) {
      appendLog('ERROR', 'api.workflow', `GitHub sync failed: ${err?.message}`);
    }
  };

  const triggerCloudRun = async () => {
    setConsoleOpen(true);
    try {
      const res = await api.triggerWorkflow({
        ref: workflow?.current_branch || 'main',
        repo: scope === 'repo' ? targetRepo || null : null,
        task,
        dry_run: dryRun,
        inspect_only: inspectOnly,
        scaffold_ideas: scaffoldIdeas,
        propose_extractions: proposeExtractions,
      });
      appendLog('INFO', 'api.workflow', res.detail);
    } catch (err) {
      appendLog('ERROR', 'api.workflow', `Cloud trigger failed: ${err?.message}`);
    }
  };

  const openRedactedEnv = async () => {
    try {
      const data = await api.exportRedactedEnv();
      setExportModal({ title: 'Redacted .env Export', filename: data.filename, content: data.content });
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.config', `Redacted .env export failed: ${err?.message}`);
    }
  };

  const openRunReport = async (run, format) => {
    try {
      const content = await api.fetchRunReport(run.id, format);
      setExportModal({
        title: format === 'json' ? `--report ${run.id}.json` : `--summary-file ${run.id}.md`,
        filename: `${run.id}.${format}`,
        content,
      });
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.runs', `Report fetch failed: ${err?.message}`);
    }
  };

  const downloadContent = (filename, content) => {
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const toggleReadiness = async (item) => {
    try {
      const next = await api.patchReadiness(item.id, !item.done);
      setReadiness(next);
    } catch (err) {
      setConsoleOpen(true);
      appendLog('ERROR', 'api.readiness', `Failed updating P0 item: ${err?.message}`);
    }
  };

  const commandItems = useMemo(
    () => [
      { id: 'v-exec', group: 'Navigate', label: 'Go to Execution (LangGraph Trace)', action: () => setActiveView('execution') },
      { id: 'v-repo', group: 'Navigate', label: 'Go to Repositories & GitHub Account Picker', action: () => setActiveView('repos') },
      { id: 'v-runs', group: 'Navigate', label: 'Go to Runs & Diffs', action: () => setActiveView('runs') },
      { id: 'v-safe', group: 'Navigate', label: 'Go to Permissions & Cloud Schedule', action: () => setActiveView('safety') },
      { id: 'v-sched', group: 'Navigate', label: 'Open Daily Cloud Schedule (24/7)', action: () => { setActiveView('safety'); setSafetyTab('schedule'); } },
      { id: 'v-conf', group: 'Navigate', label: 'Go to Configuration & Gemini Backup Keys', action: () => setActiveView('config') },
      { id: 'c-dry', group: 'Actions', label: 'Dispatch Dry Run (--dry-run)', action: () => dispatchRun(null, { dryRun: true, inspectOnly: false }) },
      { id: 'c-insp', group: 'Actions', label: 'Dispatch Inspect Only (--inspect-only --dry-run)', action: () => dispatchRun(null, { dryRun: true, inspectOnly: true }) },
      { id: 'c-gh', group: 'Actions', label: 'Fetch All My GitHub Repositories', action: () => { setActiveView('repos'); loadGitHubRepos(); } },
      { id: 'c-check', group: 'Diagnostics', label: 'Run Health Check (--check)', action: () => runDiagnostic('--check') },
      { id: 'c-status', group: 'Diagnostics', label: 'Print SQLite Budget Status (--status)', action: () => runDiagnostic('--status') },
      { id: 'c-audit', group: 'Diagnostics', label: 'Print Static & Live Audit (--audit)', action: () => runDiagnostic('--audit') },
      { id: 'c-notify', group: 'Diagnostics', label: 'Test Discord Webhook (--test-notify)', action: () => runDiagnostic('--test-notify') },
      { id: 'c-refresh', group: 'System', label: 'Refresh Repos, Locks & State', action: () => loadAll() },
      { id: 't-theme', group: 'System', label: `Switch to ${dark ? 'Light' : 'Dark'} Mode`, action: () => setDark((d) => !d) },
    ],
    [dark, targetRepo, task, scope, dryRun, inspectOnly, noNotify, maxRetries, loadAll, loadGitHubRepos]
  );

  const filteredCommands = commandItems.filter((c) =>
    c.label.toLowerCase().includes(cmdQuery.toLowerCase())
  );

  const repos = reposMeta.repos || [];
  const filteredGhRepos = useMemo(() => {
    const list = ghAccount?.repos || [];
    const q = ghSearch.trim().toLowerCase();
    return list.filter((r) => {
      if (q && !r.full_name.toLowerCase().includes(q) && !(r.language || '').toLowerCase().includes(q)) {
        return false;
      }
      if (ghFilter === 'selected') return r.opted_in;
      if (ghFilter === 'private') return r.private;
      if (ghFilter === 'public') return !r.private;
      if (ghFilter === 'hide_forks') return !r.fork && !r.archived;
      return true;
    });
  }, [ghAccount, ghSearch, ghFilter]);

  const selectedRun = runs.find((r) => r.id === selectedRunId) || runs[0] || null;
  const selectedRepoObj = repos.find((r) => r.id === selectedRepoId) || repos[0] || null;
  const selectedNodeMeta = LANGGRAPH_NODES.find((n) => n.id === selectedNodeId) || LANGGRAPH_NODES[0];
  const selectedNodeState = nodeStates[selectedNodeId] || emptyNodeStates()[selectedNodeId];
  const filteredLogs = logs.filter((l) => (logFilter === 'ALL' ? true : l.level === logFilter));
  const dockerOnline = Boolean(health?.docker_healthy);

  const tabFields = useMemo(
    () => (configState.fields || []).filter((f) => f.tab === configTab),
    [configState.fields, configTab]
  );

  const dangerFields = useMemo(
    () => (configState.fields || []).filter((f) => f.tab === 'danger'),
    [configState.fields]
  );

  const permissionControlFields = useMemo(() => {
    const wanted = new Set([
      'AUTONOMY_TIER',
      'TIER2_MAX_DIFF_LINES',
      'NEW_REPOS_PRIVATE_BY_DEFAULT',
      'ENABLE_OSV_CHECK',
      'NOTIFY_ON_NO_ACTION',
      'AI_READY_LABEL',
      'IDEAS_REPO',
      'IDEAS_APPROVED_LABEL',
    ]);
    return (configState.fields || []).filter((f) => wanted.has(f.key));
  }, [configState.fields]);

  const t = dark
    ? {
        base: 'bg-[#09090B] text-[#EDEDEF]',
        panel: 'bg-[#0D0D10]',
        hover: 'hover:bg-[#131317]',
        active: 'bg-[#131317]',
        border: 'border-[#202024]',
        ink: 'text-[#EDEDEF]',
        ink2: 'text-[#A1A1AA]',
        ink3: 'text-[#71717A]',
        btnPrimary: 'bg-[#EDEDEF] text-[#09090B] hover:bg-[#D4D4D8]',
        btnSubtle: 'bg-[#131317] text-[#EDEDEF] border-[#27272A] hover:bg-[#1C1C21]',
        input: 'bg-[#09090B] border-[#27272A] text-[#EDEDEF]',
      }
    : {
        base: 'bg-[#FAFAFA] text-[#18181B]',
        panel: 'bg-[#FFFFFF]',
        hover: 'hover:bg-[#F4F4F5]',
        active: 'bg-[#F4F4F5]',
        border: 'border-[#E4E4E7]',
        ink: 'text-[#18181B]',
        ink2: 'text-[#52525B]',
        ink3: 'text-[#71717A]',
        btnPrimary: 'bg-[#18181B] text-[#FFFFFF] hover:bg-[#27272A]',
        btnSubtle: 'bg-[#FFFFFF] text-[#18181B] border-[#E4E4E7] hover:bg-[#F4F4F5]',
        input: 'bg-[#FFFFFF] border-[#E4E4E7] text-[#18181B]',
      };

  const stateTone = (state) => {
    if (state === 'PASS' || state === 'CLEAN' || state === 'clean') return 'text-emerald-500';
    if (state === 'FAIL' || state === 'BLOCKED' || state === 'OFFLINE' || state === 'vulnerable') return 'text-rose-500';
    if (state === 'DRAFT' || state === 'DRY-RUN' || state === 'UNKNOWN' || state === 'unknown' || state === 'check_failed' || state === 'RUNNING') return 'text-amber-500';
    return t.ink3;
  };

  const stateDot = (state) => {
    if (state === 'PASS' || state === 'CLEAN' || state === 'clean') return 'bg-emerald-500';
    if (state === 'FAIL' || state === 'BLOCKED' || state === 'OFFLINE' || state === 'vulnerable') return 'bg-rose-500';
    if (state === 'DRAFT' || state === 'DRY-RUN' || state === 'UNKNOWN' || state === 'unknown' || state === 'check_failed' || state === 'RUNNING') return 'bg-amber-500';
    return 'bg-zinc-500';
  };

  const localScheduleDisplay = utcHourMinToLocalString(workflowDraft.utc_hour, workflowDraft.utc_minute);
  const localTzName = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Local';

  return (
    <div className={`h-screen w-screen overflow-hidden flex flex-col select-none ${t.base}`}>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap');
        body { font-family: 'Inter', system-ui, -apple-system, sans-serif; }
        .mono { font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace; font-variant-numeric: tabular-nums; }
        ::-webkit-scrollbar { width: 5px; height: 5px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb { background: ${dark ? '#27272A' : '#D4D4D8'}; }
      `}</style>

      {/* ==================== 1. TOP 40px UTILITY & TELEMETRY BAR ==================== */}
      <header className={`h-10 shrink-0 ${t.panel} border-b ${t.border} px-3 flex items-center justify-between gap-3`}>
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex items-center gap-2">
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" className={t.ink}>
              <rect x="1.5" y="1.5" width="13" height="13" stroke="currentColor" strokeWidth="1.5" />
              <path d="M5 11V5H8.5C9.88 5 11 6.12 11 7.5C11 8.88 9.88 10 8.5 10H5" stroke="currentColor" strokeWidth="1.5" />
            </svg>
            <span className="text-[12.5px] font-semibold tracking-tight">repo-maintainer</span>
          </div>
          <span className={`mono text-[11px] ${t.ink3}`}>v{health?.package_version || '0.2.0'}</span>
          {health?.git?.available && (
            <span className={`hidden lg:inline mono text-[11px] ${t.ink3} border-l ${t.border} pl-2.5 truncate`}>
              {health.git.branch}
            </span>
          )}
        </div>

        <button
          onClick={() => {
            setCmdOpen(true);
            setCmdQuery('');
          }}
          className={`hidden md:flex items-center justify-between gap-8 px-2.5 h-6 rounded-md border ${t.border} ${t.base} ${t.ink3} hover:${t.ink} text-[11.5px] transition-colors`}
        >
          <span className="flex items-center gap-1.5">
            <Search size={12} strokeWidth={1.75} />
            <span>Search commands, repos, CLI flags...</span>
          </span>
          <span className="mono text-[10.5px] opacity-80">⌘K</span>
        </button>

        <div className={`flex items-center mono text-[11px] divide-x ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
          <div className="px-2.5 flex items-center gap-1.5" title="Primary + backup Gemini API key slots">
            <span className={t.ink3}>Keys</span>
            <span className={geminiKeySummary.configured > 0 ? t.ink : 'text-rose-500'}>
              {geminiKeySummary.configured}/{geminiKeySummary.total}
            </span>
          </div>
          <div className="px-2.5 flex items-center gap-1.5" title={statusData?.day_boundary_note || 'UTC day quota'}>
            <span className={t.ink3}>PRs</span>
            <span className={t.ink}>
              {statusData ? `${statusData.prs_opened}/${statusData.max_prs}` : '—'}
            </span>
          </div>
          <div className="hidden sm:flex px-2.5 items-center gap-1.5">
            <span className={t.ink3}>Tokens</span>
            <span className={t.ink}>
              {statusData
                ? `${(statusData.tokens_spent / 1000).toFixed(1)}k/${statusData.max_tokens / 1000}k`
                : '—'}
            </span>
          </div>
          <button
            onClick={() => runDiagnostic('--check')}
            title={health?.docker_error || 'Re-probe Docker daemon via GET /api/health'}
            className={`px-2.5 flex items-center gap-1.5 ${t.hover} h-10 transition-colors`}
          >
            <span className={`w-1.5 h-1.5 rounded-full ${dockerOnline ? 'bg-emerald-500' : 'bg-rose-500'}`} />
            <span className={t.ink3}>Docker:</span>
            <span className={dockerOnline ? t.ink : 'text-rose-500'}>
              {health ? (dockerOnline ? 'Online' : 'Offline') : '—'}
            </span>
          </button>
          <div className="hidden lg:flex px-2.5 items-center gap-1.5">
            <span className={t.ink3}>Mode:</span>
            <span className={dryRun ? 'text-amber-500' : 'text-rose-500'}>{dryRun ? 'DRY-RUN' : 'LIVE'}</span>
          </div>
          <div className="pl-2 flex items-center gap-1">
            <button
              onClick={() => loadAll()}
              title="Refresh live state"
              className={`p-1.5 rounded-md ${t.ink2} ${t.hover}`}
            >
              <RefreshCw size={12} strokeWidth={1.75} className={loading ? 'animate-spin' : ''} />
            </button>
            <button
              onClick={() => setDark((d) => !d)}
              title="Toggle Dark/Light Mode"
              className={`p-1.5 rounded-md ${t.ink2} ${t.hover}`}
            >
              {dark ? <Sun size={13} strokeWidth={1.75} /> : <Moon size={13} strokeWidth={1.75} />}
            </button>
            <button
              onClick={() => setInspectorOpen((o) => !o)}
              title="Toggle Right Inspector"
              className={`p-1.5 rounded-md ${inspectorOpen ? t.ink : t.ink3} ${t.hover}`}
            >
              <PanelRight size={13} strokeWidth={1.75} />
            </button>
          </div>
        </div>
      </header>

      {/* ==================== INLINE CONNECTION / ENV / DOCKER BANNERS ==================== */}
      {apiBanner && (
        <div className={`px-3 py-1.5 border-b ${t.border} ${apiBanner.tone === 'amber' ? 'bg-amber-500/10 text-amber-500' : 'bg-rose-500/10 text-rose-500'} flex flex-wrap items-center justify-between gap-2 mono text-[11px]`}>
          <span className="flex items-center gap-2">
            <AlertTriangle size={13} />
            {apiBanner.text}
          </span>
          <div className="flex items-center gap-2">
            {authRequired && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  setStoredControlToken(tokenDraft);
                  loadAll();
                }}
                className="flex items-center gap-1.5"
              >
                <input
                  type="password"
                  placeholder="X-Control-Token"
                  value={tokenDraft}
                  onChange={(e) => setTokenDraft(e.target.value)}
                  className={`h-6 px-2 rounded-md border ${t.input} text-[11px] focus:outline-none`}
                />
                <button type="submit" className={`h-6 px-2 rounded-md border ${t.btnSubtle}`}>
                  Save Token
                </button>
              </form>
            )}
            <button onClick={() => loadAll()} className={`h-6 px-2 rounded-md border ${t.btnSubtle}`}>
              Retry
            </button>
          </div>
        </div>
      )}

      {!apiBanner && health && !health.env_file_present && (
        <div className={`px-3 py-1 border-b ${t.border} bg-amber-500/10 text-amber-500 mono text-[11px] flex items-center justify-between gap-2`}>
          <span className="flex items-center gap-2">
            <AlertTriangle size={12} />
            Missing `.env`: copy `.env.example` to `.env` with `GITHUB_TOKEN`, `GEMINI_API_KEY`, and `OPTED_IN_REPOS` for live runs.
          </span>
          <span className={t.ink3}>Overrides saved to data/config_overrides.json</span>
        </div>
      )}

      {!apiBanner && health && !dockerOnline && (
        <div className={`px-3 py-1 border-b ${t.border} bg-rose-500/10 text-rose-500 mono text-[11px] flex items-center justify-between gap-2`}>
          <span className="flex items-center gap-2">
            <AlertTriangle size={12} />
            Docker daemon offline (fail-closed): local sandboxed runs blocked. `--inspect-only`, `--check`, `--status`, GitHub repo selection & Cloud Schedule remain available.
          </span>
        </div>
      )}

      {/* ==================== 2. MAIN 3-PANE FULL-BLEED WORKSPACE ==================== */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* ---------- LEFT NAVIGATION RAIL (216px) ---------- */}
        <aside className={`w-[216px] shrink-0 ${t.panel} border-r ${t.border} flex flex-col justify-between`}>
          <nav className="py-2">
            {[
              { id: 'execution', label: 'Execution', icon: Activity },
              { id: 'repos', label: 'Repositories', icon: GitBranch, count: repos.length },
              { id: 'runs', label: 'Runs & Diffs', icon: GitPullRequest, count: runs.length },
              { id: 'safety', label: 'Permissions & Cloud', icon: Shield, count: workflow ? `${String(workflow.utc_hour).padStart(2, '0')}:${String(workflow.utc_minute).padStart(2, '0')}` : `${readiness.done_count}/9` },
              { id: 'config', label: 'Configuration', icon: Sliders },
            ].map((item) => {
              const Icon = item.icon;
              const isAct = activeView === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => setActiveView(item.id)}
                  className={`w-full h-8 px-3 flex items-center justify-between text-[12.5px] border-l-2 transition-colors ${
                    isAct
                      ? `${t.active} ${t.ink} font-medium ${dark ? 'border-l-[#EDEDEF]' : 'border-l-[#18181B]'}`
                      : `border-l-transparent ${t.ink2} ${t.hover}`
                  }`}
                >
                  <span className="flex items-center gap-2.5 truncate">
                    <Icon size={14} strokeWidth={1.75} className={isAct ? t.ink : t.ink3} />
                    <span className="truncate">{item.label}</span>
                  </span>
                  {item.count !== undefined && <span className={`mono text-[10.5px] ${t.ink3}`}>{item.count}</span>}
                </button>
              );
            })}
          </nav>

          {/* Bottom Pinned Live Local Git & Cloud Schedule Snapshot */}
          <div className={`p-3 border-t ${t.border} space-y-1.5 text-[11px]`}>
            <div className="flex items-center justify-between">
              <span className={`mono font-medium ${t.ink}`}>Cloud Cron</span>
              <span className={`mono text-[10px] ${workflow?.on_default_branch ? 'text-emerald-500' : 'text-amber-500'}`}>
                {workflow?.on_default_branch ? 'ACTIVE ON MAIN' : 'FEATURE BRANCH'}
              </span>
            </div>
            <div className={`mono text-[10.5px] ${t.ink2} truncate`}>
              {workflow ? `${workflow.cron} UTC (${localScheduleDisplay} ${localTzName})` : '—'}
            </div>
            <div className={`mono text-[10px] ${t.ink3} truncate`}>
              {health?.git?.branch || 'No git branch'} · {health?.git?.head_sha || '—'}
            </div>
            <div className={`pt-1.5 mt-1.5 border-t ${t.border} mono text-[10.5px] flex items-center gap-1.5 ${t.ink2}`}>
              <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${selectedRun ? stateDot(selectedRun.outcome) : 'bg-zinc-500'}`} />
              <span className="truncate">
                {selectedRun ? `${selectedRun.id}: ${selectedRun.outcome}` : 'No persisted runs'}
              </span>
            </div>
          </div>
        </aside>

        {/* ---------- CENTER WORKSPACE PANE ---------- */}
        <main className="flex-1 flex flex-col min-w-0 overflow-hidden">
          {/* ===== VIEW 1: EXECUTION (LANGGRAPH WATERFALL) ===== */}
          {activeView === 'execution' && (
            <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
              <div className={`shrink-0 ${t.panel} border-b ${t.border} px-4 py-2.5 space-y-2`}>
                <div className="flex flex-wrap items-center gap-2 text-[12px]">
                  <div className={`inline-flex rounded-md border ${t.border} overflow-hidden mono text-[11px]`}>
                    <button
                      onClick={() => setScope('repo')}
                      className={`px-2 py-1 ${scope === 'repo' ? t.active + ' ' + t.ink : t.ink3}`}
                    >
                      --repo
                    </button>
                    <button
                      onClick={() => setScope('all')}
                      className={`px-2 py-1 border-l ${t.border} ${scope === 'all' ? t.active + ' ' + t.ink : t.ink3}`}
                    >
                      --all
                    </button>
                  </div>

                  {scope === 'repo' && (
                    <select
                      value={targetRepo}
                      onChange={(e) => setTargetRepo(e.target.value)}
                      disabled={repos.length === 0}
                      className={`h-7 px-2 rounded-md border mono text-[11.5px] ${t.input} focus:outline-none disabled:opacity-50`}
                    >
                      {repos.length === 0 ? (
                        <option value="">OPTED_IN_REPOS empty</option>
                      ) : (
                        repos.map((r) => (
                          <option key={r.id} value={r.name}>
                            {r.name}
                          </option>
                        ))
                      )}
                    </select>
                  )}

                  <select
                    value={task}
                    onChange={(e) => setTask(e.target.value)}
                    className={`h-7 px-2 rounded-md border mono text-[11.5px] ${t.input} focus:outline-none`}
                  >
                    <option value="auto">--task auto</option>
                    <option value="docs_sync">--task docs_sync</option>
                    <option value="tests_hygiene">--task tests_hygiene</option>
                    <option value="dependency_update">--task dependency_update</option>
                    <option value="issue_to_code">--task issue_to_code</option>
                  </select>

                  <div className={`flex items-center gap-1.5 h-7 px-2 rounded-md border ${t.border} mono text-[11px]`}>
                    <span className={t.ink3}>retries</span>
                    <input
                      type="number"
                      min={1}
                      max={10}
                      value={maxRetries}
                      onChange={(e) => setMaxRetries(Math.max(1, Math.min(10, Number(e.target.value) || 1)))}
                      className={`w-8 bg-transparent text-center ${t.ink} focus:outline-none`}
                    />
                  </div>

                  {[
                    { label: '--dry-run', val: dryRun, set: setDryRun },
                    { label: '--inspect-only', val: inspectOnly, set: setInspectOnly },
                    { label: '--no-notify', val: noNotify, set: setNoNotify },
                    { label: '--scaffold-ideas', val: scaffoldIdeas, set: setScaffoldIdeas },
                    { label: '--propose-extractions', val: proposeExtractions, set: setProposeExtractions },
                  ].map((f) => (
                    <button
                      key={f.label}
                      onClick={() => f.set((v) => !v)}
                      className={`h-7 px-2 rounded-md border mono text-[11px] transition-colors ${
                        f.val
                          ? `${t.active} ${t.ink} ${dark ? 'border-[#3F3F46]' : 'border-[#A1A1AA]'}`
                          : `border-transparent ${t.ink3} ${t.hover}`
                      }`}
                    >
                      {f.val ? '✓ ' : ''}
                      {f.label}
                    </button>
                  ))}

                  <span
                    title="CLI parser accepts --resume, --max-runtime, and --verbose, but they are unimplemented no-ops in src/main.py"
                    className={`mono text-[10px] px-2 py-1 rounded-md border ${t.border} ${t.ink3}`}
                  >
                    NO-OP flags: --resume · --max-runtime · --verbose
                  </span>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className={`flex-1 min-w-[240px] flex items-center justify-between gap-2 px-2.5 h-7 rounded-md border ${t.border} ${t.base} mono text-[11.5px]`}>
                    <span className={`truncate ${t.ink2} select-text`}>{cliCommand}</span>
                    <button
                      onClick={() => copyToClipboard(cliCommand, 'cli')}
                      className={`shrink-0 ${t.ink3} hover:${t.ink}`}
                      title="Copy CLI command"
                    >
                      {copiedId === 'cli' ? <Check size={12} className="text-emerald-500" /> : <Copy size={12} />}
                    </button>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      onClick={() => runDiagnostic('--check')}
                      className={`h-7 px-2.5 rounded-md border mono text-[11px] ${t.btnSubtle}`}
                    >
                      --check
                    </button>
                    <button
                      onClick={() => runDiagnostic('--status')}
                      className={`h-7 px-2.5 rounded-md border mono text-[11px] ${t.btnSubtle}`}
                    >
                      --status
                    </button>
                    <button
                      onClick={() => runDiagnostic('--audit')}
                      className={`h-7 px-2.5 rounded-md border mono text-[11px] ${t.btnSubtle}`}
                    >
                      --audit
                    </button>
                    {!activeRunId ? (
                      <button
                        onClick={() => dispatchRun()}
                        disabled={(repos.length === 0 && !scaffoldIdeas) || (!dockerOnline && !inspectOnly)}
                        title={
                          !dockerOnline && !inspectOnly
                            ? 'Docker daemon offline: enable --inspect-only or start Docker'
                            : repos.length === 0 && !scaffoldIdeas
                            ? 'Configure OPTED_IN_REPOS first'
                            : 'Dispatch run via POST /api/runs'
                        }
                        className={`h-7 px-3 rounded-md text-[12px] font-medium flex items-center gap-1.5 transition-colors disabled:opacity-40 ${t.btnPrimary}`}
                      >
                        <Play size={12} strokeWidth={2} />
                        Dispatch Run
                      </button>
                    ) : (
                      <button
                        onClick={abortActiveRun}
                        className="h-7 px-3 rounded-md text-[12px] font-medium flex items-center gap-1.5 bg-rose-500/15 text-rose-500 border border-rose-500/40"
                      >
                        <Square size={12} strokeWidth={2} />
                        Abort
                      </button>
                    )}
                  </div>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto">
                <table className="w-full text-left border-collapse">
                  <thead className={`sticky top-0 z-10 ${t.panel} border-b ${t.border} mono text-[10.5px] uppercase ${t.ink3}`}>
                    <tr>
                      <th className="py-2 pl-4 pr-2 w-12 font-medium">STEP</th>
                      <th className="py-2 px-3 w-52 font-medium">NODE</th>
                      <th className="py-2 px-3 font-medium">TIMELINE / WATERFALL</th>
                      <th className="py-2 px-3 w-28 font-medium">OUTCOME</th>
                      <th className="py-2 pl-3 pr-4 w-24 text-right font-medium">DURATION</th>
                    </tr>
                  </thead>
                  <tbody className={`divide-y ${dark ? 'divide-[#18181B]' : 'divide-[#F4F4F5]'} text-[12.5px]`}>
                    {LANGGRAPH_NODES.map((node) => {
                      const st = nodeStates[node.id] || emptyNodeStates()[node.id];
                      const isSel = selectedNodeId === node.id;
                      return (
                        <tr
                          key={node.id}
                          onClick={() => setSelectedNodeId(node.id)}
                          className={`cursor-pointer transition-colors ${isSel ? t.active : t.hover}`}
                        >
                          <td className={`py-2.5 pl-4 pr-2 mono text-[11px] ${t.ink3}`}>{node.step}</td>
                          <td className="py-2.5 px-3">
                            <div className={`mono text-[12px] font-medium ${t.ink}`}>{node.id}</div>
                            <div className={`text-[11px] ${t.ink3} truncate max-w-[260px]`}>{node.summary}</div>
                          </td>
                          <td className="py-2.5 px-3">
                            <div className={`h-2 w-full ${dark ? 'bg-[#18181B]' : 'bg-[#F4F4F5]'} relative overflow-hidden`}>
                              {st.bar_width > 0 && (
                                <div
                                  className={`h-full absolute transition-all duration-300 ${
                                    st.outcome === 'FAIL' || st.outcome === 'BLOCKED'
                                      ? 'bg-rose-500'
                                      : st.outcome === 'RUNNING' || st.outcome === 'DRY-RUN' || st.outcome === 'DRAFT'
                                      ? 'bg-amber-500'
                                      : dark
                                      ? 'bg-[#EDEDEF]'
                                      : 'bg-[#18181B]'
                                  }`}
                                  style={{ left: `${st.bar_start}%`, width: `${st.bar_width}%` }}
                                />
                              )}
                            </div>
                          </td>
                          <td className="py-2.5 px-3">
                            <span className={`inline-flex items-center gap-1.5 mono text-[11px] ${stateTone(st.outcome)}`}>
                              <span className={`w-1.5 h-1.5 rounded-full ${stateDot(st.outcome)}`} />
                              {st.outcome}
                            </span>
                          </td>
                          <td className={`py-2.5 pl-3 pr-4 text-right mono text-[11.5px] ${t.ink2}`}>{st.duration}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* ===== VIEW 2: REPOSITORIES, ALLOWLIST & ALL GITHUB ACCOUNT REPOS ===== */}
          {activeView === 'repos' && (
            <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
              <div className={`shrink-0 ${t.panel} border-b ${t.border} px-4 py-2.5 flex flex-wrap items-center justify-between gap-2`}>
                <form onSubmit={handleAddRepo} className="flex items-center gap-2">
                  <input
                    type="text"
                    placeholder="owner/repo"
                    value={newRepoInput}
                    onChange={(e) => {
                      setNewRepoInput(e.target.value);
                      setNewRepoErr('');
                    }}
                    className={`h-7 w-52 px-2.5 rounded-md border mono text-[11.5px] ${t.input} focus:outline-none`}
                  />
                  <button type="submit" className={`h-7 px-3 rounded-md text-[12px] font-medium flex items-center gap-1.5 ${t.btnPrimary}`}>
                    <Plus size={12} />
                    Add to OPTED_IN_REPOS
                  </button>
                  {newRepoErr && <span className="mono text-[11px] text-rose-500">{newRepoErr}</span>}
                </form>
                <div className="flex items-center gap-2">
                  <button
                    onClick={loadGitHubRepos}
                    disabled={ghLoading}
                    className={`h-7 px-2.5 rounded-md border mono text-[11px] flex items-center gap-1.5 ${t.btnSubtle}`}
                  >
                    <RefreshCw size={11} className={ghLoading ? 'animate-spin' : ''} />
                    Load All My GitHub Repos
                  </button>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto divide-y divide-[#202024]">
                {/* Section A: Active OPTED_IN_REPOS */}
                <section>
                  <div className={`px-4 py-2 ${t.panel} border-b ${t.border} flex items-center justify-between`}>
                    <span className={`mono text-[10.5px] uppercase ${t.ink3}`}>
                      Active Allowlist (OPTED_IN_REPOS · {repos.length})
                    </span>
                    <span className={`mono text-[10.5px] ${t.ink3}`}>
                      {reposMeta.lock_warning || 'SQLite locks · 2h TTL · local-only'}
                    </span>
                  </div>
                  {repos.length === 0 ? (
                    <div className={`p-5 text-center mono text-[11.5px] ${t.ink3}`}>
                      No opted-in repositories selected yet. Select repositories from your GitHub account below or enter `owner/repo` above.
                    </div>
                  ) : (
                    <table className="w-full text-left border-collapse">
                      <thead className={`${t.panel} border-b ${t.border} mono text-[10.5px] uppercase ${t.ink3}`}>
                        <tr>
                          <th className="py-2 pl-4 pr-3 font-medium">REPOSITORY (ROTATION)</th>
                          <th className="py-2 px-3 font-medium">LOCK STATE (2H TTL)</th>
                          <th className="py-2 px-3 font-medium">LATEST RUN</th>
                          <th className="py-2 px-3 font-medium">STATUS</th>
                          <th className="py-2 pl-3 pr-4 text-right font-medium">ACTIONS</th>
                        </tr>
                      </thead>
                      <tbody className={`divide-y ${dark ? 'divide-[#18181B]' : 'divide-[#F4F4F5]'} text-[12.5px]`}>
                        {repos.map((r) => {
                          const isSel = selectedRepoId === r.id;
                          const locked = Boolean(r.lock?.locked);
                          return (
                            <tr
                              key={r.id}
                              onClick={() => setSelectedRepoId(r.id)}
                              className={`cursor-pointer transition-colors ${isSel ? t.active : t.hover}`}
                            >
                              <td className="py-2 pl-4 pr-3">
                                <div className="flex items-center gap-2">
                                  <span className={`mono text-[10.5px] ${t.ink3}`}>#{r.rotation_index}</span>
                                  <span className={`mono text-[12px] font-medium ${t.ink}`}>{r.name}</span>
                                </div>
                              </td>
                              <td className="py-2 px-3 mono text-[11.5px]">
                                {locked ? (
                                  <span className="inline-flex items-center gap-1.5 text-amber-500">
                                    <Lock size={12} /> {r.lock.ttl_display}
                                  </span>
                                ) : (
                                  <span className={`inline-flex items-center gap-1.5 ${t.ink3}`}>
                                    <Unlock size={12} /> Unlocked
                                  </span>
                                )}
                              </td>
                              <td className={`py-2 px-3 mono text-[11px] ${t.ink2}`}>
                                {r.latest_run ? `${r.latest_run.run_id} (${r.latest_run.outcome})` : '—'}
                              </td>
                              <td className="py-2 px-3 mono text-[11px]">
                                <span className={r.paused ? 'text-amber-500' : t.ink2}>{r.status}</span>
                              </td>
                              <td className="py-2 pl-3 pr-4 text-right" onClick={(e) => e.stopPropagation()}>
                                <div className="inline-flex items-center gap-1">
                                  <button
                                    onClick={() => dispatchRun(r.name, { dryRun: true, inspectOnly: true })}
                                    className={`px-2 py-1 rounded-md border mono text-[10.5px] ${t.btnSubtle}`}
                                  >
                                    Inspect
                                  </button>
                                  <button
                                    disabled={!dockerOnline}
                                    onClick={() => dispatchRun(r.name, { dryRun: true, inspectOnly: false })}
                                    className={`px-2 py-1 rounded-md border mono text-[10.5px] disabled:opacity-40 ${t.btnSubtle}`}
                                  >
                                    Dry Run
                                  </button>
                                  <button
                                    onClick={() => toggleLockRepo(r)}
                                    className={`px-2 py-1 rounded-md border mono text-[10.5px] ${t.btnSubtle}`}
                                  >
                                    {locked ? 'Unlock' : 'Lock'}
                                  </button>
                                  <button
                                    onClick={() => togglePauseRepo(r)}
                                    className={`px-2 py-1 rounded-md border mono text-[10.5px] ${t.btnSubtle}`}
                                  >
                                    {r.paused ? 'Resume' : 'Pause'}
                                  </button>
                                  <button
                                    onClick={() => toggleOptInRepo(r.name, true)}
                                    className={`px-2 py-1 rounded-md border mono text-[10.5px] text-rose-500 ${t.btnSubtle}`}
                                  >
                                    Remove
                                  </button>
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </section>

                {/* Section B: All GitHub Account Repositories */}
                <section>
                  <div className={`px-4 py-2 ${t.panel} border-b ${t.border} flex flex-wrap items-center justify-between gap-2`}>
                    <div className="flex items-center gap-2">
                      <span className={`mono text-[10.5px] uppercase ${t.ink3}`}>
                        All GitHub Account Repositories
                        {ghAccount?.login ? ` (@${ghAccount.login} · ${ghAccount.repos.length})` : ''}
                      </span>
                      {ghAccount?.token_kind && ghAccount.token_kind !== 'missing' && (
                        <span className={`mono text-[10px] px-1.5 py-0.5 rounded border ${t.border} ${t.ink3}`}>
                          {ghAccount.token_kind}
                        </span>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <input
                        type="text"
                        placeholder="Filter repos or language..."
                        value={ghSearch}
                        onChange={(e) => setGhSearch(e.target.value)}
                        className={`h-6 w-44 px-2 rounded-md border mono text-[11px] ${t.input} focus:outline-none`}
                      />
                      {[
                        { id: 'all', label: 'All' },
                        { id: 'selected', label: 'Selected' },
                        { id: 'private', label: 'Private' },
                        { id: 'public', label: 'Public' },
                        { id: 'hide_forks', label: 'No Forks/Archived' },
                      ].map((f) => (
                        <button
                          key={f.id}
                          onClick={() => setGhFilter(f.id)}
                          className={`h-6 px-2 rounded-md border mono text-[10.5px] ${
                            ghFilter === f.id ? `${t.active} ${t.ink} ${t.border}` : `border-transparent ${t.ink3} ${t.hover}`
                          }`}
                        >
                          {f.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {ghLoading ? (
                    <div className={`p-6 text-center mono text-[11.5px] ${t.ink3}`}>
                      Querying GitHub account repositories...
                    </div>
                  ) : ghAccount && !ghAccount.connected ? (
                    <div className="p-4 bg-amber-500/10 text-amber-500 mono text-[11.5px] flex items-center justify-between gap-2">
                      <span>{ghAccount.error || 'Unable to query GitHub repositories.'}</span>
                      <button onClick={loadGitHubRepos} className={`h-6 px-2 rounded border ${t.btnSubtle}`}>
                        Retry
                      </button>
                    </div>
                  ) : filteredGhRepos.length === 0 ? (
                    <div className={`p-6 text-center mono text-[11.5px] ${t.ink3}`}>
                      No repositories match your filter.
                    </div>
                  ) : (
                    <table className="w-full text-left border-collapse">
                      <thead className={`${t.panel} border-b ${t.border} mono text-[10.5px] uppercase ${t.ink3}`}>
                        <tr>
                          <th className="py-2 pl-4 pr-2 w-12 font-medium">ALLOW</th>
                          <th className="py-2 px-3 font-medium">REPOSITORY</th>
                          <th className="py-2 px-3 font-medium">VISIBILITY</th>
                          <th className="py-2 px-3 font-medium">STACK</th>
                          <th className="py-2 px-3 font-medium">BRANCH</th>
                          <th className="py-2 pl-3 pr-4 text-right font-medium">TOKEN ACCESS</th>
                        </tr>
                      </thead>
                      <tbody className={`divide-y ${dark ? 'divide-[#18181B]' : 'divide-[#F4F4F5]'} text-[12px]`}>
                        {filteredGhRepos.map((gr) => (
                          <tr
                            key={gr.full_name}
                            onClick={() => toggleOptInRepo(gr.full_name, gr.opted_in)}
                            className={`cursor-pointer transition-colors ${gr.opted_in ? t.active : t.hover}`}
                          >
                            <td className="py-2 pl-4 pr-2" onClick={(e) => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                checked={gr.opted_in}
                                onChange={() => toggleOptInRepo(gr.full_name, gr.opted_in)}
                                className="accent-emerald-500 cursor-pointer"
                              />
                            </td>
                            <td className="py-2 px-3">
                              <span className={`mono font-medium ${t.ink}`}>{gr.full_name}</span>
                              {gr.fork && <span className={`ml-2 mono text-[10px] ${t.ink3}`}>fork</span>}
                              {gr.archived && <span className="ml-2 mono text-[10px] text-amber-500">archived</span>}
                            </td>
                            <td className={`py-2 px-3 mono text-[11px] ${gr.private ? t.ink2 : 'text-emerald-500'}`}>
                              {gr.private ? 'private' : 'public'}
                            </td>
                            <td className={`py-2 px-3 mono text-[11px] ${t.ink3}`}>{gr.language || '—'}</td>
                            <td className={`py-2 px-3 mono text-[11px] ${t.ink3}`}>{gr.default_branch}</td>
                            <td className={`py-2 pl-3 pr-4 text-right mono text-[11px] ${gr.permissions?.push ? 'text-emerald-500' : 'text-amber-500'}`}>
                              {gr.permissions?.admin ? 'admin' : gr.permissions?.push ? 'push' : 'read-only'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </section>
              </div>
            </div>
          )}

          {/* ===== VIEW 3: RUNS & DIFFS ===== */}
          {activeView === 'runs' && (
            <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
              <div className={`max-h-[38%] overflow-y-auto border-b ${t.border}`}>
                {runs.length === 0 ? (
                  <div className={`p-6 text-center mono text-[12px] ${t.ink3}`}>
                    No persisted runs yet. Dispatch a `--dry-run` or `--inspect-only` run from Execution.
                  </div>
                ) : (
                  <table className="w-full text-left border-collapse">
                    <thead className={`sticky top-0 ${t.panel} border-b ${t.border} mono text-[10.5px] uppercase ${t.ink3}`}>
                      <tr>
                        <th className="py-2 pl-4 pr-3 font-medium">RUN ID</th>
                        <th className="py-2 px-3 font-medium">REPOSITORY</th>
                        <th className="py-2 px-3 font-medium">TASK</th>
                        <th className="py-2 px-3 font-medium">OUTCOME</th>
                        <th className="py-2 px-3 font-medium">TOKENS</th>
                        <th className="py-2 pl-3 pr-4 text-right font-medium">TIMESTAMP</th>
                      </tr>
                    </thead>
                    <tbody className={`divide-y ${dark ? 'divide-[#18181B]' : 'divide-[#F4F4F5]'} text-[12px]`}>
                      {runs.map((r) => (
                        <tr
                          key={r.id}
                          onClick={() => {
                            setSelectedRunId(r.id);
                            setSelectedDiffFileIdx(0);
                          }}
                          className={`cursor-pointer transition-colors ${selectedRun?.id === r.id ? t.active : t.hover}`}
                        >
                          <td className={`py-2 pl-4 pr-3 mono font-medium ${t.ink}`}>{r.id}</td>
                          <td className={`py-2 px-3 mono ${t.ink2}`}>{r.repo}</td>
                          <td className={`py-2 px-3 mono ${t.ink2}`}>{r.task}</td>
                          <td className="py-2 px-3">
                            <span className={`inline-flex items-center gap-1.5 mono text-[11px] ${stateTone(r.outcome)}`}>
                              <span className={`w-1.5 h-1.5 rounded-full ${stateDot(r.outcome)}`} />
                              {r.outcome} · {r.outcome_detail}
                            </span>
                          </td>
                          <td className={`py-2 px-3 mono ${t.ink2}`}>{Number(r.tokens || 0).toLocaleString()}</td>
                          <td className={`py-2 pl-3 pr-4 text-right mono text-[11px] ${t.ink3}`}>{r.timestamp}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              {selectedRun && (
                <div className={`flex-1 overflow-y-auto divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                  {(selectedRun.osv_status === 'unknown' ||
                    selectedRun.osv_status === 'check_failed' ||
                    selectedRun.osv_status === 'vulnerable') && (
                    <div
                      className={`px-4 py-2 border-b flex items-center gap-2 text-[12px] ${
                        selectedRun.osv_status === 'vulnerable'
                          ? 'bg-rose-500/10 border-rose-500/30 text-rose-500'
                          : 'bg-amber-500/10 border-amber-500/30 text-amber-500'
                      }`}
                    >
                      <AlertTriangle size={14} className="shrink-0" />
                      <span className="mono text-[11.5px]">
                        OSV STATUS {selectedRun.osv_status.toUpperCase()}: {selectedRun.osv_detail}
                      </span>
                    </div>
                  )}

                  <div className={`px-4 py-3 ${t.panel}`}>
                    <div className="flex items-center justify-between mb-2">
                      <span className={`mono text-[10.5px] uppercase ${t.ink3}`}>
                        6-Point Fail-Closed Push Gate · {selectedRun.id} ({selectedRun.branch})
                      </span>
                      <div className="flex items-center gap-1.5">
                        <button
                          onClick={() => openRunReport(selectedRun, 'json')}
                          className={`px-2 py-1 rounded-md border mono text-[10.5px] flex items-center gap-1 ${t.btnSubtle}`}
                        >
                          <Download size={11} /> --report JSON
                        </button>
                        <button
                          onClick={() => openRunReport(selectedRun, 'md')}
                          className={`px-2 py-1 rounded-md border mono text-[10.5px] flex items-center gap-1 ${t.btnSubtle}`}
                        >
                          <Download size={11} /> --summary-file MD
                        </button>
                      </div>
                    </div>
                    <div className={`grid grid-cols-2 lg:grid-cols-3 border ${t.border} divide-y lg:divide-y-0 lg:divide-x ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                      {(selectedRun.push_gate || []).map((g, i) => (
                        <div key={i} className="p-2.5">
                          <div className="flex items-center justify-between text-[11.5px]">
                            <span className={`font-medium ${t.ink}`}>{g.label}</span>
                            <span className={`mono text-[10.5px] ${stateTone(g.state)}`}>{g.state}</span>
                          </div>
                          <div className={`mono text-[10.5px] ${t.ink3} mt-0.5 truncate`}>{g.detail}</div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="flex flex-col">
                    <div className={`px-4 h-9 ${t.panel} border-b ${t.border} flex items-center justify-between`}>
                      <div className="flex items-center gap-1">
                        {!selectedRun.files || selectedRun.files.length === 0 ? (
                          <span className={`mono text-[11px] ${t.ink3}`}>No file edits</span>
                        ) : (
                          selectedRun.files.map((f, idx) => (
                            <button
                              key={f.path}
                              onClick={() => setSelectedDiffFileIdx(idx)}
                              className={`px-2.5 h-9 border-b-2 mono text-[11.5px] ${
                                selectedDiffFileIdx === idx
                                  ? `${t.ink} ${dark ? 'border-[#EDEDEF]' : 'border-[#18181B]'}`
                                  : `border-transparent ${t.ink3}`
                              }`}
                            >
                              {f.path}
                            </button>
                          ))
                        )}
                      </div>
                      <span className={`mono text-[11px] ${t.ink3}`}>
                        Edits: {selectedRun.edits_count} / 8 max · {selectedRun.diff_lines} lines
                      </span>
                    </div>

                    {selectedRun.files?.[selectedDiffFileIdx] && (
                      <div className="py-2 mono text-[11.5px] leading-5 overflow-x-auto select-text">
                        {selectedRun.files[selectedDiffFileIdx].lines.map((l, idx) => {
                          if (l.type === 'hunk') {
                            return (
                              <div key={idx} className={`px-4 py-0.5 ${t.ink3} ${t.panel}`}>
                                {l.text}
                              </div>
                            );
                          }
                          const cls =
                            l.type === 'add'
                              ? 'bg-emerald-500/10 text-emerald-500'
                              : l.type === 'del'
                              ? 'bg-rose-500/10 text-rose-500'
                              : t.ink2;
                          return (
                            <div key={idx} className={`flex px-4 ${cls}`}>
                              <span className={`w-8 shrink-0 text-right pr-2 select-none ${t.ink3}`}>{l.o}</span>
                              <span className={`w-8 shrink-0 text-right pr-3 select-none ${t.ink3}`}>{l.n}</span>
                              <span className="w-4 shrink-0 select-none">{l.type === 'add' ? '+' : l.type === 'del' ? '-' : ' '}</span>
                              <span className="whitespace-pre">{l.text}</span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ===== VIEW 4: PERMISSIONS, CLOUD SCHEDULE & P0 READINESS ===== */}
          {activeView === 'safety' && (
            <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
              <div className={`shrink-0 ${t.panel} border-b ${t.border} px-4 h-10 flex items-center justify-between gap-2`}>
                <div className="flex items-center gap-1 h-full">
                  {[
                    { id: 'permissions', label: 'Permissions & Autonomy' },
                    { id: 'schedule', label: 'Cloud Schedule (24/7)' },
                    { id: 'readiness', label: `P0 Readiness (${readiness.done_count}/${readiness.total_count})` },
                  ].map((tab) => (
                    <button
                      key={tab.id}
                      onClick={() => setSafetyTab(tab.id)}
                      className={`px-2.5 h-full border-b-2 text-[12px] transition-colors ${
                        safetyTab === tab.id
                          ? `${t.ink} font-medium ${dark ? 'border-[#EDEDEF]' : 'border-[#18181B]'}`
                          : `border-transparent ${t.ink3} hover:${t.ink}`
                      }`}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className={`flex-1 overflow-y-auto divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                {/* SUB-TAB 1: PERMISSIONS & AUTONOMY */}
                {safetyTab === 'permissions' && (
                  <>
                    <section className="p-4">
                      <div className={`mono text-[10.5px] uppercase ${t.ink3} mb-2.5`}>1. GitHub Token & Cross-Repo Access</div>
                      <div className={`border ${t.border} divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'} text-[12px]`}>
                        <div className="p-3 flex justify-between gap-4">
                          <span className={t.ink3}>Local GITHUB_TOKEN</span>
                          <span className={`mono ${ghTokenInfo?.valid ? 'text-emerald-500' : 'text-amber-500'}`}>
                            {ghTokenInfo?.valid
                              ? `Valid (@${ghTokenInfo.login}, ${ghTokenInfo.token_kind}, rate ${ghTokenInfo.rate_limit_remaining}/${ghTokenInfo.rate_limit_limit})`
                              : ghTokenInfo?.error || 'Not checked'}
                          </span>
                        </div>
                        <div className="p-3 flex justify-between gap-4">
                          <span className={t.ink3}>OAuth Scopes</span>
                          <span className={`mono ${t.ink}`}>
                            {ghTokenInfo?.scopes?.length ? ghTokenInfo.scopes.join(', ') : ghTokenInfo?.token_kind === 'fine_grained_pat' ? 'Fine-grained PAT (per-repo permissions)' : '—'}
                          </span>
                        </div>
                        <div className="p-3 text-[11.5px] text-amber-500 bg-amber-500/5">
                          Cloud Actions note: GitHub&apos;s built-in `github.token` only writes to the repository hosting the workflow. To run across all your opted-in GitHub repos on schedule, add a PAT secret named `AGENT_GITHUB_TOKEN` in GitHub Repo Settings → Secrets and variables → Actions.
                        </div>
                      </div>
                    </section>

                    <section className="p-4">
                      <div className={`mono text-[10.5px] uppercase ${t.ink3} mb-2.5`}>2. Agent Write &amp; Task Permissions</div>
                      <div className={`border ${t.border} divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                        {permissionControlFields.map((pf) => (
                          <div key={pf.key} className="p-3 flex items-center justify-between gap-4">
                            <div className="min-w-0">
                              <div className={`mono text-[12px] font-medium ${t.ink}`}>{pf.key}</div>
                              <div className={`text-[11.5px] ${t.ink3}`}>{pf.hint}</div>
                            </div>
                            <div className="w-52 shrink-0 flex justify-end">
                              {pf.type === 'select' ? (
                                <select
                                  value={configDrafts[pf.key] ?? pf.value}
                                  onChange={(e) => {
                                    const v = e.target.value;
                                    setConfigDrafts((p) => ({ ...p, [pf.key]: v }));
                                    patchSingleConfig(pf.key, v);
                                  }}
                                  className={`w-full h-7 px-2 rounded-md border mono text-[11.5px] ${t.input}`}
                                >
                                  {pf.options.map((opt) => (
                                    <option key={opt} value={opt}>{opt}</option>
                                  ))}
                                </select>
                              ) : pf.type === 'boolean' ? (
                                <button
                                  onClick={() => patchSingleConfig(pf.key, !Boolean(pf.value))}
                                  className={`h-7 px-3 rounded-md border mono text-[11px] ${t.btnSubtle}`}
                                >
                                  {String(Boolean(pf.value)).toUpperCase()}
                                </button>
                              ) : (
                                <input
                                  type={pf.type}
                                  value={configDrafts[pf.key] ?? ''}
                                  onChange={(e) =>
                                    setConfigDrafts((p) => ({
                                      ...p,
                                      [pf.key]: pf.type === 'number' ? Number(e.target.value) : e.target.value,
                                    }))
                                  }
                                  onBlur={() => {
                                    const v = configDrafts[pf.key];
                                    if (v !== pf.value) patchSingleConfig(pf.key, v);
                                  }}
                                  className={`w-full h-7 px-2 rounded-md border mono text-[11.5px] ${t.input}`}
                                />
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    </section>

                    <section className="p-4">
                      <div className={`mono text-[10.5px] uppercase text-rose-500 mb-2.5`}>3. Danger Zone Controls</div>
                      <div className={`border ${t.border} divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                        {dangerFields.map((df) => (
                          <div key={df.key} className="p-3 flex items-center justify-between gap-4">
                            <div>
                              <div className={`mono text-[12px] font-medium ${t.ink}`}>{df.key}</div>
                              <div className={`text-[11.5px] ${t.ink3}`}>{df.hint}</div>
                            </div>
                            <button
                              onClick={() => triggerDangerToggle(df.key, Boolean(df.value))}
                              className={`h-7 px-3 rounded-md border mono text-[11px] ${
                                df.value ? 'bg-rose-500/15 text-rose-500 border-rose-500/40' : t.btnSubtle
                              }`}
                            >
                              {df.value ? 'ENABLED' : 'FALSE'}
                            </button>
                          </div>
                        ))}
                      </div>
                    </section>

                    <section className="p-4">
                      <div className={`mono text-[10.5px] uppercase ${t.ink3} mb-2.5`}>4. Enforced Hard Security Boundaries</div>
                      <div className={`grid grid-cols-1 md:grid-cols-2 border ${t.border} divide-y md:divide-y-0 md:divide-x ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'} text-[12px]`}>
                        <div className={`divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                          <div className="p-3 flex justify-between gap-4">
                            <span className={t.ink3}>Allowlist</span>
                            <span className={`mono ${t.ink} text-right`}>Explicit OPTED_IN_REPOS ({health?.repos_count ?? 0})</span>
                          </div>
                          <div className="p-3 flex justify-between gap-4">
                            <span className={t.ink3}>Protected Branches</span>
                            <span className={`mono ${t.ink} text-right`}>main, master, production, develop, release/*, hotfix/*</span>
                          </div>
                        </div>
                        <div className={`divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                          <div className="p-3 flex justify-between gap-4">
                            <span className={t.ink3}>Docker Isolation</span>
                            <span className={`mono ${t.ink} text-right`}>--network none · RO root/ws · UID 65534 · cap-drop ALL</span>
                          </div>
                          <div className="p-3 flex justify-between gap-4">
                            <span className={t.ink3}>Secret Scanner</span>
                            <span className={`mono ${t.ink} text-right`}>GitHub/Google/AWS/OpenAI/Stripe/Keys/DB/.env*</span>
                          </div>
                        </div>
                      </div>
                    </section>
                  </>
                )}

                {/* SUB-TAB 2: CLOUD SCHEDULE & WORKFLOW PERMISSIONS */}
                {safetyTab === 'schedule' && (
                  <>
                    <section className="p-4 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <div className={`mono text-[10.5px] uppercase ${t.ink3}`}>
                            Daily Automatic Schedule (Runs in GitHub Actions without your laptop)
                          </div>
                          <div className={`text-[11.5px] ${t.ink2} mt-0.5`}>
                            Configures <span className="mono">.github/workflows/agent_cron.yml</span>
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button onClick={saveWorkflowSchedule} className={`h-7 px-3 rounded-md text-[12px] font-medium ${t.btnPrimary}`}>
                            Save Workflow
                          </button>
                          <button onClick={syncToGitHubVars} className={`h-7 px-2.5 rounded-md border mono text-[11px] ${t.btnSubtle}`}>
                            Sync Vars to GitHub
                          </button>
                          <button onClick={triggerCloudRun} className={`h-7 px-2.5 rounded-md border mono text-[11px] ${t.btnSubtle}`}>
                            Trigger Cloud Run
                          </button>
                        </div>
                      </div>

                      <div className={`border ${t.border} divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                        <div className="p-3 flex flex-wrap items-center justify-between gap-4">
                          <div>
                            <div className={`mono text-[12px] font-medium ${t.ink}`}>Daily Run Time ({localTzName})</div>
                            <div className={`text-[11.5px] ${t.ink3}`}>
                              Converted to UTC cron: <span className="mono">{workflowDraft.utc_minute} {workflowDraft.utc_hour} * * *</span>
                            </div>
                          </div>
                          <div className="flex items-center gap-2">
                            <input
                              type="time"
                              value={localScheduleDisplay}
                              onChange={(e) => {
                                const { utcHour, utcMinute } = localTimeStringToUtc(e.target.value);
                                setWorkflowDraft((p) => ({ ...p, utc_hour: utcHour, utc_minute: utcMinute }));
                              }}
                              className={`h-7 px-2 rounded-md border mono text-[11.5px] ${t.input}`}
                            />
                            <span className={`mono text-[11px] ${t.ink3}`}>
                              ({String(workflowDraft.utc_hour).padStart(2, '0')}:{String(workflowDraft.utc_minute).padStart(2, '0')} UTC)
                            </span>
                          </div>
                        </div>

                        <div className="p-3 flex items-center justify-between gap-4">
                          <div>
                            <div className={`mono text-[12px] font-medium ${t.ink}`}>Scheduled Run Mode</div>
                            <div className={`text-[11.5px] ${t.ink3}`}>
                              Choose whether the daily automatic cron opens PRs (LIVE) or only tests changes (DRY-RUN).
                            </div>
                          </div>
                          <button
                            onClick={() => setWorkflowDraft((p) => ({ ...p, scheduled_dry_run: !p.scheduled_dry_run }))}
                            className={`h-7 px-3 rounded-md border mono text-[11px] ${
                              workflowDraft.scheduled_dry_run ? t.btnSubtle : 'bg-emerald-500/15 text-emerald-500 border-emerald-500/40'
                            }`}
                          >
                            {workflowDraft.scheduled_dry_run ? 'DRY-RUN ONLY' : 'LIVE PR CREATION'}
                          </button>
                        </div>

                        <div className="p-3 flex items-center justify-between gap-4">
                          <div>
                            <div className={`mono text-[12px] font-medium ${t.ink}`}>Manual Dispatch Default Dry-Run</div>
                            <div className={`text-[11.5px] ${t.ink3}`}>Default value of `dry_run` when clicking Run Workflow in GitHub UI.</div>
                          </div>
                          <button
                            onClick={() => setWorkflowDraft((p) => ({ ...p, manual_default_dry_run: !p.manual_default_dry_run }))}
                            className={`h-7 px-3 rounded-md border mono text-[11px] ${t.btnSubtle}`}
                          >
                            {String(workflowDraft.manual_default_dry_run).toUpperCase()}
                          </button>
                        </div>

                        <div className="p-3 flex items-center justify-between gap-4">
                          <div>
                            <div className={`mono text-[12px] font-medium ${t.ink}`}>Workflow Timeout (minutes)</div>
                            <div className={`text-[11.5px] ${t.ink3}`}>Range: 5–60 minutes per scheduled GitHub Actions run.</div>
                          </div>
                          <input
                            type="number"
                            min={5}
                            max={60}
                            value={workflowDraft.timeout_minutes}
                            onChange={(e) =>
                              setWorkflowDraft((p) => ({ ...p, timeout_minutes: Math.max(5, Math.min(60, Number(e.target.value) || 30)) }))
                            }
                            className={`w-20 h-7 px-2 rounded-md border mono text-[11.5px] ${t.input}`}
                          />
                        </div>
                      </div>
                    </section>

                    <section className="p-4 space-y-2.5">
                      <div className={`mono text-[10.5px] uppercase ${t.ink3}`}>
                        GitHub Actions Workflow Token Permissions (agent_cron.yml)
                      </div>
                      <div className={`border ${t.border} divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                        {[
                          { key: 'contents', label: 'contents', hint: 'Required as `write` to push ai/<task>-YYYY-MM-DD branches.' },
                          { key: 'pull_requests', label: 'pull-requests', hint: 'Required as `write` to open Draft/normal PRs.' },
                          { key: 'issues', label: 'issues', hint: 'Required as `write` to comment on ai-ready issues & propose extractions.' },
                        ].map((perm) => (
                          <div key={perm.key} className="p-3 flex items-center justify-between gap-4">
                            <div>
                              <div className={`mono text-[12px] font-medium ${t.ink}`}>{perm.label}</div>
                              <div className={`text-[11.5px] ${t.ink3}`}>{perm.hint}</div>
                            </div>
                            <select
                              value={workflowDraft.permissions[perm.key]}
                              onChange={(e) =>
                                setWorkflowDraft((p) => ({
                                  ...p,
                                  permissions: { ...p.permissions, [perm.key]: e.target.value },
                                }))
                              }
                              className={`h-7 px-2.5 rounded-md border mono text-[11.5px] ${t.input}`}
                            >
                              <option value="write">write</option>
                              <option value="read">read</option>
                            </select>
                          </div>
                        ))}
                      </div>
                    </section>

                    <section className="p-4 space-y-2">
                      <div className={`mono text-[10.5px] uppercase ${t.ink3}`}>Cloud Automation Readiness</div>
                      <div className={`border ${t.border} p-3 space-y-1.5 text-[11.5px] ${t.ink2}`}>
                        {(workflow?.cloud_readiness_notes || []).map((note, idx) => (
                          <div key={idx} className="flex items-start gap-2">
                            <span className={`mono ${t.ink3}`}>•</span>
                            <span>{note}</span>
                          </div>
                        ))}
                        <div className="pt-1 mono text-[11px] text-amber-500">
                          GitHub Secrets to add in repo Settings: `GEMINI_API_KEY`, `GEMINI_API_KEY_BACKUP_1..4` (optional backups), `AGENT_GITHUB_TOKEN` (for multi-repo access), `DISCORD_WEBHOOK_URL` (optional).
                        </div>
                      </div>

                      {workflowSyncResult && (
                        <div className={`border ${t.border} p-3 mono text-[11px] space-y-1`}>
                          <div className={workflowSyncResult.ok ? 'text-emerald-500' : 'text-amber-500'}>
                            Sync target: {workflowSyncResult.target_repo || 'unknown'}
                          </div>
                          {(workflowSyncResult.results || []).map((item) => (
                            <div key={item.name} className="flex justify-between">
                              <span className={t.ink2}>{item.name}</span>
                              <span className={item.ok ? 'text-emerald-500' : 'text-rose-500'}>{item.detail}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </section>
                  </>
                )}

                {/* SUB-TAB 3: P0 READINESS CHECKLIST */}
                {safetyTab === 'readiness' && (
                  <section className="p-4">
                    <div className="flex items-center justify-between mb-2.5">
                      <span className={`mono text-[10.5px] uppercase ${t.ink3}`}>
                        P0 Production Readiness Checklist (PROJECT_REPORT.md)
                      </span>
                      <div className="flex items-center gap-2.5">
                        <span className={`mono text-[11.5px] ${t.ink}`}>{readiness.done_count} / {readiness.total_count}</span>
                        <div className={`w-28 h-1.5 ${dark ? 'bg-[#18181B]' : 'bg-[#E4E4E7]'}`}>
                          <div
                            className="h-full bg-emerald-500 transition-all"
                            style={{ width: `${(readiness.done_count / Math.max(1, readiness.total_count)) * 100}%` }}
                          />
                        </div>
                      </div>
                    </div>
                    <div className={`border ${t.border} divide-y ${dark ? 'divide-[#202024]' : 'divide-[#E4E4E7]'}`}>
                      {(readiness.items || []).map((item, idx) => (
                        <label key={item.id} className={`p-2.5 flex items-start gap-3 cursor-pointer ${t.hover}`}>
                          <input
                            type="checkbox"
                            checked={item.done}
                            onChange={() => toggleReadiness(item)}
                            className="mt-1 accent-emerald-500"
                          />
                          <div className="min-w-0">
                            <div className={`text-[12.5px] font-medium ${item.done ? 'line-through ' + t.ink3 : t.ink}`}>
                              <span className={`mono text-[11px] mr-2 ${t.ink3}`}>P0-{idx + 1}</span>
                              {item.title}
                            </div>
                            <div className={`text-[11.5px] ${t.ink3} mt-0.5`}>{item.detail}</div>
                          </div>
                        </label>
                      ))}
                    </div>
                  </section>
                )}
              </div>
            </div>
          )}

          {/* ===== VIEW 5: CONFIGURATION (src/config.py + 4 GEMINI BACKUP KEYS) ===== */}
          {activeView === 'config' && (
            <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
              <div className={`shrink-0 ${t.panel} border-b ${t.border} px-4 h-10 flex items-center justify-between gap-2`}>
                <div className="flex items-center gap-1 h-full">
                  {[
                    { id: 'core', label: 'Core & Models' },
                    { id: 'sandbox', label: 'Sandbox & Limits' },
                    { id: 'budgets', label: 'Budgets & Scheduling' },
                    { id: 'notify', label: 'Keys & Notifications' },
                  ].map((tab) => (
                    <button
                      key={tab.id}
                      onClick={() => setConfigTab(tab.id)}
                      className={`px-2.5 h-full border-b-2 text-[12px] transition-colors ${
                        configTab === tab.id
                          ? `${t.ink} font-medium ${dark ? 'border-[#EDEDEF]' : 'border-[#18181B]'}`
                          : `border-transparent ${t.ink3} hover:${t.ink}`
                      }`}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => runDiagnostic('--test-notify')}
                    className={`h-7 px-2.5 rounded-md border mono text-[11px] ${t.btnSubtle}`}
                  >
                    --test-notify
                  </button>
                  <button
                    onClick={openRedactedEnv}
                    className={`h-7 px-3 rounded-md text-[11.5px] font-medium flex items-center gap-1.5 ${t.btnPrimary}`}
                  >
                    <Download size={12} />
                    Export Redacted .env
                  </button>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto">
                <table className="w-full text-left border-collapse">
                  <thead className={`sticky top-0 ${t.panel} border-b ${t.border} mono text-[10.5px] uppercase ${t.ink3}`}>
                    <tr>
                      <th className="py-2 pl-4 pr-3 font-medium">SETTING (src/config.py)</th>
                      <th className="py-2 px-3 w-32 font-medium">STATUS</th>
                      <th className="py-2 px-3 w-72 font-medium">VALUE</th>
                      <th className="py-2 pl-3 pr-4 font-medium">CONSTRAINT / NOTES</th>
                    </tr>
                  </thead>
                  <tbody className={`divide-y ${dark ? 'divide-[#18181B]' : 'divide-[#F4F4F5]'} text-[12px]`}>
                    {tabFields.map((field) => {
                      const val = configDrafts[field.key] ?? field.value;
                      const secretDraft = secretDrafts[field.key] || '';
                      return (
                        <tr key={field.key} className={t.hover}>
                          <td className={`py-2.5 pl-4 pr-3 mono font-medium ${t.ink}`}>{field.key}</td>
                          <td className="py-2.5 px-3">
                            <span className={`mono text-[10px] ${field.wiring_status === 'WIRED' ? 'text-emerald-500' : 'text-amber-500'}`}>
                              {field.wiring_status === 'WIRED' ? 'WIRED' : 'DECLARED ONLY'}
                            </span>
                          </td>
                          <td className="py-2.5 px-3">
                            {field.is_secret ? (
                              <div className="flex items-center gap-1.5">
                                <input
                                  type="password"
                                  placeholder={field.is_configured ? '[REDACTED] (enter new to replace)' : 'Paste key to save in .env'}
                                  value={secretDraft}
                                  onChange={(e) => setSecretDrafts((p) => ({ ...p, [field.key]: e.target.value }))}
                                  className={`flex-1 h-7 px-2 rounded-md border mono text-[11px] ${t.input}`}
                                />
                                <button
                                  disabled={!secretDraft.trim() || !configState.env_file_present}
                                  onClick={() => patchSingleConfig(field.key, secretDraft)}
                                  title={!configState.env_file_present ? 'Create .env first to save secrets' : 'Write-only save to .env'}
                                  className={`h-7 px-2 rounded-md border mono text-[10.5px] disabled:opacity-40 ${t.btnSubtle}`}
                                >
                                  Save
                                </button>
                                <span className={`mono text-[10px] shrink-0 ${field.is_configured ? 'text-emerald-500' : t.ink3}`}>
                                  {field.is_configured ? 'set' : 'empty'}
                                </span>
                              </div>
                            ) : field.type === 'select' ? (
                              <select
                                value={val}
                                onChange={(e) => {
                                  const next = e.target.value;
                                  setConfigDrafts((p) => ({ ...p, [field.key]: next }));
                                  patchSingleConfig(field.key, next);
                                }}
                                className={`w-full h-7 px-2 rounded-md border mono text-[11.5px] ${t.input}`}
                              >
                                {field.options.map((o) => (
                                  <option key={o} value={o}>{o}</option>
                                ))}
                              </select>
                            ) : field.type === 'boolean' ? (
                              <button
                                onClick={() => patchSingleConfig(field.key, !Boolean(field.value))}
                                className={`h-7 px-2.5 rounded-md border mono text-[11px] ${t.btnSubtle}`}
                              >
                                {String(Boolean(field.value))}
                              </button>
                            ) : (
                              <input
                                type={field.type}
                                step={field.step || '1'}
                                value={val ?? ''}
                                onChange={(e) =>
                                  setConfigDrafts((p) => ({
                                    ...p,
                                    [field.key]: field.type === 'number' ? Number(e.target.value) : e.target.value,
                                  }))
                                }
                                onBlur={() => {
                                  if (val !== field.value) {
                                    patchSingleConfig(field.key, val);
                                  }
                                }}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter' && val !== field.value) {
                                    patchSingleConfig(field.key, val);
                                  }
                                }}
                                className={`w-full h-7 px-2 rounded-md border mono text-[11.5px] ${t.input}`}
                              />
                            )}
                          </td>
                          <td className={`py-2.5 pl-3 pr-4 text-[11.5px] ${t.ink3}`}>{field.hint}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </main>

        {/* ---------- RIGHT CONTEXTUAL INSPECTOR PANE (340px) ---------- */}
        {inspectorOpen && (
          <aside className={`w-[340px] shrink-0 ${t.panel} border-l ${t.border} flex flex-col min-h-0 overflow-hidden`}>
            <div className={`h-9 px-3 border-b ${t.border} flex items-center justify-between`}>
              <span className={`mono text-[10.5px] uppercase ${t.ink3}`}>
                Inspector · {activeView === 'execution' ? 'Node' : activeView === 'repos' ? 'Repository' : activeView === 'runs' ? 'Run' : 'Context'}
              </span>
              <button onClick={() => setInspectorOpen(false)} className={`${t.ink3} hover:${t.ink}`}>
                <X size={13} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-3 space-y-3 text-[12px]">
              {activeView === 'execution' && (
                <>
                  <div>
                    <div className={`mono text-[12.5px] font-medium ${t.ink}`}>{selectedNodeMeta.id}</div>
                    <div className={`mono text-[11px] ${t.ink3} mt-0.5`}>{selectedNodeMeta.module}</div>
                  </div>
                  <div className={`p-2.5 border ${t.border} ${t.base} mono text-[11px] space-y-1`}>
                    <div className="flex justify-between">
                      <span className={t.ink3}>Outcome</span>
                      <span className={stateTone(selectedNodeState.outcome)}>{selectedNodeState.outcome}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className={t.ink3}>Duration</span>
                      <span className={t.ink}>{selectedNodeState.duration}</span>
                    </div>
                  </div>
                  <div>
                    <div className={`mono text-[10.5px] uppercase ${t.ink3} mb-1.5`}>State Payload (JSON)</div>
                    <pre className={`p-2.5 border ${t.border} ${t.base} mono text-[11px] ${t.ink2} overflow-x-auto whitespace-pre-wrap select-text leading-relaxed`}>
                      {JSON.stringify(selectedNodeState.payload, null, 2)}
                    </pre>
                  </div>
                </>
              )}

              {activeView === 'repos' && (
                selectedRepoObj ? (
                  <>
                    <div>
                      <div className={`mono text-[12px] font-medium ${t.ink} break-all`}>{selectedRepoObj.name}</div>
                      <div className={`mono text-[11px] ${t.ink3} mt-0.5`}>Rotation #{selectedRepoObj.rotation_index}</div>
                    </div>
                    <div className={`p-2.5 border ${t.border} ${t.base} mono text-[11px] space-y-1.5`}>
                      <div className="flex justify-between"><span className={t.ink3}>Paused</span><span className={t.ink}>{String(selectedRepoObj.paused)}</span></div>
                      <div className="flex justify-between"><span className={t.ink3}>SQLite Lock</span><span className={t.ink}>{selectedRepoObj.lock?.locked ? selectedRepoObj.lock.ttl_display : 'Unlocked'}</span></div>
                      <div className="flex justify-between"><span className={t.ink3}>Latest Run</span><span className={t.ink}>{selectedRepoObj.latest_run?.run_id || '—'}</span></div>
                      <div className="flex justify-between"><span className={t.ink3}>DB Path</span><span className={`${t.ink2} truncate max-w-[160px]`}>{reposMeta.storage_path}</span></div>
                    </div>
                    <div className={`p-2.5 border ${t.border} ${t.base} text-[11.5px] ${t.ink2} leading-relaxed`}>
                      {selectedRepoObj.notes}
                    </div>
                  </>
                ) : (
                  <div className={`p-2.5 border ${t.border} ${t.base} mono text-[11px] ${t.ink3}`}>
                    Select repositories from your GitHub account to add them to OPTED_IN_REPOS.
                  </div>
                )
              )}

              {activeView === 'runs' && selectedRun && (
                <>
                  <div>
                    <div className={`mono text-[12.5px] font-medium ${t.ink}`}>{selectedRun.id}</div>
                    <div className={`mono text-[11px] ${t.ink3} mt-0.5`}>{selectedRun.repo}</div>
                  </div>
                  <div className={`p-2.5 border ${t.border} ${t.base} mono text-[11px] space-y-1.5`}>
                    <div className="flex justify-between"><span className={t.ink3}>OSV Status</span><span className={stateTone(selectedRun.osv_status)}>{selectedRun.osv_status.toUpperCase()}</span></div>
                    <div className="flex justify-between"><span className={t.ink3}>Files Indexed</span><span className={t.ink}>{selectedRun.context?.files ?? 0}/{selectedRun.context?.max_files ?? 35}</span></div>
                    <div className="flex justify-between"><span className={t.ink3}>Prompt Chars</span><span className={t.ink}>{(selectedRun.context?.chars ?? 0).toLocaleString()}/{(selectedRun.context?.max_chars ?? 45000).toLocaleString()}</span></div>
                    <div className="flex justify-between"><span className={t.ink3}>Excluded</span><span className={`${t.ink2} truncate max-w-[160px]`}>{selectedRun.context?.excluded}</span></div>
                  </div>
                  <div className={`p-2.5 border ${t.border} ${t.base} text-[11.5px] ${t.ink2} leading-relaxed`}>
                    {selectedRun.osv_detail}
                  </div>
                </>
              )}

              {(activeView === 'safety' || activeView === 'config') && (
                <div className={`p-2.5 border ${t.border} ${t.base} mono text-[11px] ${t.ink2} space-y-2 leading-relaxed`}>
                  <div className={t.ink}>Active Runtime Posture</div>
                  <div>APP_ENV={health?.app_env || '—'}</div>
                  <div>AUTONOMY_TIER={health?.autonomy_tier || '—'}</div>
                  <div>GEMINI_KEYS={geminiKeySummary.configured}/{geminiKeySummary.total} configured</div>
                  <div>GITHUB_TOKEN={health?.github_token_configured ? 'configured' : 'missing'}</div>
                  <div>DISCORD_WEBHOOK={health?.discord_webhook_configured ? 'configured' : 'missing'}</div>
                  <div>DOCKER_HEALTHY={String(dockerOnline)}</div>
                  <div>CLOUD_CRON={workflow ? `${workflow.cron} UTC` : '—'}</div>
                  <div>P0_READINESS={readiness.done_count}/{readiness.total_count}</div>
                  <div>PERSISTENCE={configState.persistence_target}</div>
                </div>
              )}
            </div>
          </aside>
        )}
      </div>

      {/* ==================== 3. BOTTOM COLLAPSIBLE STRUCTURED LOG CONSOLE ==================== */}
      <footer className={`shrink-0 ${t.panel} border-t ${t.border}`}>
        <div className="h-7 px-3 flex items-center justify-between mono text-[11px]">
          <button
            onClick={() => setConsoleOpen((o) => !o)}
            className={`flex items-center gap-2 ${t.ink2} hover:${t.ink}`}
          >
            <Terminal size={12} strokeWidth={1.75} />
            <span>Console</span>
            <span className={t.ink3}>({logs.length})</span>
            {consoleOpen ? <ChevronDown size={12} /> : <ChevronUp size={12} />}
          </button>

          <div className="flex items-center gap-2">
            {consoleOpen && (
              <div className="flex items-center gap-1">
                {['ALL', 'INFO', 'WARN', 'ERROR'].map((lvl) => (
                  <button
                    key={lvl}
                    onClick={() => setLogFilter(lvl)}
                    className={`px-1.5 py-0.5 rounded-md text-[10px] ${logFilter === lvl ? t.active + ' ' + t.ink : t.ink3}`}
                  >
                    {lvl}
                  </button>
                ))}
              </div>
            )}
            <button onClick={() => setLogs([])} className={`${t.ink3} hover:${t.ink}`}>
              Clear
            </button>
          </div>
        </div>

        {consoleOpen && (
          <div className={`h-[190px] overflow-y-auto ${t.base} border-t ${t.border} px-3 py-2 mono text-[11px] space-y-1 select-text`}>
            {filteredLogs.length === 0 ? (
              <div className={t.ink3}>No log entries matching filter.</div>
            ) : (
              filteredLogs.map((l) => (
                <div key={l.id} className="flex items-start gap-2 leading-snug">
                  <span className={`${t.ink3} shrink-0`}>{l.ts}</span>
                  <span className={`w-11 shrink-0 ${l.level === 'ERROR' ? 'text-rose-500' : l.level === 'WARN' ? 'text-amber-500' : t.ink2}`}>
                    {l.level}
                  </span>
                  <span className={`w-40 shrink-0 truncate ${t.ink3}`}>{l.mod}</span>
                  <span className={`${t.ink} break-all`}>{l.msg}</span>
                </div>
              ))
            )}
          </div>
        )}
      </footer>

      {/* ==================== 4. COMMAND PALETTE (⌘K) ==================== */}
      {cmdOpen && (
        <div
          onClick={() => setCmdOpen(false)}
          className="fixed inset-0 z-50 bg-black/60 flex items-start justify-center pt-24 px-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className={`w-full max-w-lg ${t.panel} border ${t.border} rounded-md overflow-hidden shadow-2xl`}
          >
            <div className={`px-3 h-10 border-b ${t.border} flex items-center gap-2`}>
              <Command size={13} className={t.ink3} />
              <input
                autoFocus
                type="text"
                placeholder="Type a command, view, or CLI flag..."
                value={cmdQuery}
                onChange={(e) => setCmdQuery(e.target.value)}
                className={`flex-1 bg-transparent text-[12.5px] ${t.ink} focus:outline-none`}
              />
              <span className={`mono text-[10px] ${t.ink3}`}>ESC</span>
            </div>
            <div className="max-h-72 overflow-y-auto py-1">
              {filteredCommands.map((c) => (
                <button
                  key={c.id}
                  onClick={() => {
                    c.action();
                    setCmdOpen(false);
                  }}
                  className={`w-full px-3 py-2 flex items-center justify-between text-[12px] ${t.hover} text-left`}
                >
                  <span className={t.ink}>{c.label}</span>
                  <span className={`mono text-[10px] ${t.ink3}`}>{c.group}</span>
                </button>
              ))}
              {filteredCommands.length === 0 && (
                <div className={`px-3 py-4 text-center mono text-[11.5px] ${t.ink3}`}>No matching commands.</div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ==================== TYPED CONFIRMATION MODAL (DANGER ZONE) ==================== */}
      {confirmModal && (
        <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4">
          <div className={`w-full max-w-md ${t.panel} border ${t.border} rounded-md overflow-hidden`}>
            <div className={`px-4 py-3 border-b ${t.border} flex items-center justify-between`}>
              <span className="text-[13px] font-semibold text-rose-500">{confirmModal.title}</span>
              <button onClick={() => setConfirmModal(null)} className={t.ink3}><X size={14} /></button>
            </div>
            <div className="p-4 space-y-3 text-[12px]">
              <p className={`${t.ink2} leading-relaxed`}>{confirmModal.body}</p>
              <div className="space-y-1.5">
                <label className={`block mono text-[11px] ${t.ink3}`}>
                  Type <span className={t.ink}>{confirmModal.phrase}</span> to confirm:
                </label>
                <input
                  autoFocus
                  type="text"
                  value={confirmText}
                  onChange={(e) => setConfirmText(e.target.value)}
                  className={`w-full h-8 px-2.5 rounded-md border mono text-[12px] ${t.input} focus:outline-none`}
                />
              </div>
            </div>
            <div className={`px-4 py-2.5 border-t ${t.border} flex justify-end gap-2`}>
              <button onClick={() => setConfirmModal(null)} className={`h-7 px-3 rounded-md border text-[12px] ${t.btnSubtle}`}>
                Cancel
              </button>
              <button
                disabled={confirmText !== confirmModal.phrase}
                onClick={async () => {
                  const key = confirmModal.key;
                  const phrase = confirmText;
                  setConfirmModal(null);
                  await patchSingleConfig(key, true, phrase);
                }}
                className="h-7 px-3 rounded-md text-[12px] font-medium bg-rose-600 text-white disabled:opacity-40"
              >
                Enable Switch
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ==================== EXPORT MODAL ==================== */}
      {exportModal && (
        <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4">
          <div className={`w-full max-w-xl ${t.panel} border ${t.border} rounded-md overflow-hidden`}>
            <div className={`px-4 py-2.5 border-b ${t.border} flex items-center justify-between`}>
              <span className={`mono text-[12px] font-medium ${t.ink}`}>{exportModal.title}</span>
              <button onClick={() => setExportModal(null)} className={t.ink3}><X size={14} /></button>
            </div>
            <div className="p-4">
              <pre className={`p-3 border ${t.border} ${t.base} mono text-[11px] ${t.ink2} max-h-80 overflow-auto select-text leading-relaxed`}>
                {exportModal.content}
              </pre>
            </div>
            <div className={`px-4 py-2.5 border-t ${t.border} flex justify-end gap-2`}>
              <button onClick={() => setExportModal(null)} className={`h-7 px-3 rounded-md border text-[12px] ${t.btnSubtle}`}>
                Close
              </button>
              <button
                onClick={() => downloadContent(exportModal.filename, exportModal.content)}
                className={`h-7 px-3 rounded-md border text-[12px] flex items-center gap-1.5 ${t.btnSubtle}`}
              >
                <Download size={12} />
                Download
              </button>
              <button
                onClick={() => copyToClipboard(exportModal.content, 'export')}
                className={`h-7 px-3 rounded-md text-[12px] font-medium flex items-center gap-1.5 ${t.btnPrimary}`}
              >
                {copiedId === 'export' ? <Check size={12} /> : <Copy size={12} />}
                {copiedId === 'export' ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
