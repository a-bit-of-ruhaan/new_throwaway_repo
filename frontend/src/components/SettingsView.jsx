import React, { useState } from 'react';
import {
  Bell,
  CalendarClock,
  CheckCircle2,
  CheckSquare,
  Cloud,
  Copy,
  Database,
  KeyRound,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Square,
} from 'lucide-react';
import { localTimeStringToUtc, utcHourMinToLocalString } from '../utils/uiHelpers';

export default function SettingsView({
  th,
  palette,
  setPalette,
  settingsTab,
  setSettingsTab,
  health,
  readyProbe,
  statusData,
  configState,
  configDrafts,
  setConfigDrafts,
  secretDrafts,
  setSecretDrafts,
  onPatchConfig,
  onTriggerDangerToggle,
  onRunDiagnostic,
  onExportEnv,
  readiness,
  onToggleReadiness,
  workflow,
  workflowDraft,
  setWorkflowDraft,
  onSaveWorkflow,
  onSyncGitHubVars,
  onTriggerCloudRun,
  workflowSyncResult,
  ghTokenInfo,
}) {
  const [showBackups, setShowBackups] = useState(false);
  const [configGroup, setConfigGroup] = useState('core');
  const [checking, setChecking] = useState(false);

  const presence = configState.secrets_presence || {};
  const fieldsByKey = Object.fromEntries((configState.fields || []).map((f) => [f.key, f]));

  const backupKeys = [
    'GEMINI_API_KEY_BACKUP_1',
    'GEMINI_API_KEY_BACKUP_2',
    'GEMINI_API_KEY_BACKUP_3',
    'GEMINI_API_KEY_BACKUP_4',
  ];
  const backupCount = backupKeys.filter((k) => Boolean(presence[k])).length;

  const saveSecret = async (key) => {
    const val = (secretDrafts[key] || '').trim();
    if (!val) return;
    await onPatchConfig(key, val);
  };

  const renderSecretRow = (key, title, help, placeholder) => {
    const isSet = Boolean(presence[key]);
    return (
      <div key={key} className="p-4 sm:p-5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-[13.5px] font-medium flex items-center gap-2">
              <span>{title}</span>
              <span className={`font-mono-tech text-[11px] ${th.text3}`}>{key}</span>
            </div>
            <p className={`text-[12px] ${th.text3} mt-0.5`}>{help}</p>
          </div>
          <span
            className={`px-2.5 py-0.5 rounded-full border text-[11px] font-medium ${
              isSet
                ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25'
                : 'bg-amber-500/10 text-amber-300 border-amber-500/25'
            }`}
          >
            {isSet ? 'Configured' : 'Not Set'}
          </span>
        </div>
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            type="password"
            value={secretDrafts[key] || ''}
            onChange={(e) => setSecretDrafts((p) => ({ ...p, [key]: e.target.value }))}
            placeholder={isSet ? 'Enter new value to rotate (existing secret hidden)' : placeholder}
            className={`flex-1 h-9 px-3 rounded-xl border ${th.border} ${th.canvas} font-mono-tech text-[12px] focus:outline-none`}
          />
          <button
            type="button"
            disabled={!(secretDrafts[key] || '').trim()}
            onClick={() => saveSecret(key)}
            className={`h-9 px-4 rounded-xl text-[12px] font-medium disabled:opacity-40 ${th.accentBg}`}
          >
            Save
          </button>
        </div>
      </div>
    );
  };

  const tabs = [
    { id: 'keys', label: 'Keys & Connections' },
    { id: 'guardrails', label: 'Safety & Danger Zone' },
    { id: 'schedule', label: 'Schedule & Automation' },
    { id: 'diagnostics', label: 'Health & Config' },
  ];

  const groupFields = (configState.fields || []).filter(
    (f) => f.tab === configGroup && !f.is_secret
  );

  const schedEnabled = Boolean(configDrafts.SCHEDULER_ENABLED);
  const schedHour = Number(configDrafts.SCHEDULER_UTC_HOUR ?? 3);
  const schedMinute = Number(configDrafts.SCHEDULER_UTC_MINUTE ?? 17);
  const schedDryRun = Boolean(configDrafts.SCHEDULED_DRY_RUN);

  return (
    <div className="flex-1 overflow-y-auto custom-scroll px-4 sm:px-8 py-8">
      <div className="max-w-4xl mx-auto space-y-6">
        <div>
          <h1 className="text-[26px] font-semibold tracking-tight">Safety & Settings</h1>
          <p className={`text-[13.5px] ${th.text2} mt-1`}>
            Beginner-friendly setup for API keys, safety guardrails, 24/7 schedules, and system diagnostics.
          </p>
        </div>

        {/* 4 Clean Tabs */}
        <div className={`flex flex-wrap items-center gap-1 border-b ${th.border}`}>
          {tabs.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setSettingsTab(tab.id)}
              className={`px-4 py-2.5 text-[13px] font-medium border-b-2 transition-colors ${
                settingsTab === tab.id ? th.text : `border-transparent ${th.text3}`
              }`}
              style={settingsTab === tab.id ? { borderBottomColor: th.accentHex } : undefined}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* TAB 1: KEYS & CONNECTIONS */}
        {settingsTab === 'keys' && (
          <div className="space-y-5">
            {!configState.env_file_present && (
              <div className="rounded-2xl border border-amber-500/25 bg-amber-500/10 p-4 text-[13px] text-amber-200">
                No <code className="font-mono-tech">.env</code> file detected yet. Copy{' '}
                <code className="font-mono-tech">.env.example</code> to <code className="font-mono-tech">.env</code> in the project root so secrets can be saved securely.
              </div>
            )}

            <div className={`rounded-2xl border ${th.border} ${th.elevated} divide-y ${th.divide} overflow-hidden`}>
              <div className="px-5 py-3.5 flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-[14px] font-semibold">
                  <KeyRound size={15} className={th.accentText} /> Core Credentials (Write-Only, Redacted)
                </span>
                {ghTokenInfo?.valid && (
                  <span className={`font-mono-tech text-[11.5px] text-emerald-300`}>
                    GitHub: @{ghTokenInfo.login} ({ghTokenInfo.rate_limit_remaining ?? '?'} API left)
                  </span>
                )}
              </div>

              {renderSecretRow(
                'GITHUB_TOKEN',
                'GitHub Personal Access Token',
                'Used to read opted-in repositories, push ai/* branches, and open Pull Requests.',
                'ghp_... or github_pat_...'
              )}

              {renderSecretRow(
                'GEMINI_API_KEY',
                'Primary Gemini 4 API Key',
                'Powers task planning and bounded code edits (never echoed back to the browser).',
                'AIza...'
              )}

              {/* Collapsible 4 Backup Keys */}
              <div className="p-4 sm:p-5 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <div className="text-[13.5px] font-medium">
                      Backup Gemini Keys ({backupCount}/4 configured)
                    </div>
                    <p className={`text-[12px] ${th.text3}`}>
                      Automatic failover if your primary key hits rate-limit or quota errors (429/ResourceExhausted).
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowBackups((v) => !v)}
                    className={`h-8 px-3 rounded-full border ${th.border} ${th.hover} text-[12px]`}
                  >
                    {showBackups ? 'Hide Slots' : 'Manage Backups'}
                  </button>
                </div>
                {showBackups && (
                  <div className={`rounded-xl border ${th.border} ${th.canvas} divide-y ${th.divide} overflow-hidden`}>
                    {backupKeys.map((bk, idx) =>
                      renderSecretRow(
                        bk,
                        `Backup Gemini Key #${idx + 1}`,
                        'Optional automatic failover key.',
                        'AIza...'
                      )
                    )}
                  </div>
                )}
              </div>

              {renderSecretRow(
                'DISCORD_WEBHOOK_URL',
                'Discord Webhook URL (Optional)',
                'Sends color-coded run embeds and daily batch digests to your Discord channel.',
                'https://discord.com/api/webhooks/...'
              )}

              {renderSecretRow(
                'DATABASE_URL',
                'PostgreSQL Database URL (Optional Cloud Persistence)',
                'Leave blank to use local SQLite WAL (data/agent_state.db). Set postgres://... for cloud multi-runner locks.',
                'postgresql://user:pass@host:5432/db'
              )}
            </div>

            {/* Notification Test & Appearance */}
            <div className={`rounded-2xl border ${th.border} ${th.elevated} divide-y ${th.divide} overflow-hidden`}>
              <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                  <div className="text-[13.5px] font-medium">Test Discord Alerts</div>
                  <div className={`text-[12px] ${th.text3}`}>
                    Sends a sample green connection embed to verify your webhook works.
                  </div>
                </div>
                <button
                  onClick={() => onRunDiagnostic('--test-notify')}
                  className={`h-8 px-3.5 rounded-full border ${th.border} ${th.hover} text-[12px] font-medium flex items-center gap-1.5 self-start sm:self-auto`}
                >
                  <Bell size={13} /> Send Test Alert
                </button>
              </div>
              <div className="p-5 space-y-3">
                <div className="text-[13.5px] font-medium">Dark Theme Palette</div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {[
                    { id: 'charcoal', name: 'Warm Charcoal (Claude Dark)', bg: '#212120', accent: '#D97757' },
                    { id: 'midnight', name: 'Midnight Slate (Gemini Dark)', bg: '#121315', accent: '#A8C7FA' },
                  ].map((p) => (
                    <button
                      key={p.id}
                      onClick={() => setPalette(p.id)}
                      className={`p-3 rounded-xl border text-left flex items-center justify-between ${
                        palette === p.id ? th.accentSoft : `${th.border} ${th.hover}`
                      }`}
                    >
                      <span className="flex items-center gap-2.5 text-[13px] font-medium">
                        <span className="w-4 h-4 rounded-full border border-white/15" style={{ backgroundColor: p.bg }} />
                        {p.name}
                      </span>
                      <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: p.accent }} />
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* TAB 2: SAFETY & DANGER ZONE */}
        {settingsTab === 'guardrails' && (
          <div className="space-y-5">
            <div className={`rounded-2xl border ${th.border} ${th.elevated} p-5 space-y-3`}>
              <h2 className="text-[14.5px] font-semibold flex items-center gap-2">
                <ShieldCheck size={16} className="text-emerald-400" /> Built-In Safety Guardrails (Always On)
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-[13px]">
                {[
                  'Allowlist-only repository access (OPTED_IN_REPOS)',
                  'Protected branch blocking (main, master, release/*, hotfix/*)',
                  'Docker sandbox: network=none, read-only, UID 65534, mem/CPU/PID caps',
                  'Deterministic secret scanner blocking credentials & .env* files',
                  'Fail-closed push gate: sandbox exit_code == 0 + 0 secrets required',
                  'Atomic distributed locks + 60s lease heartbeats + global/per-repo quotas',
                ].map((b, i) => (
                  <div key={i} className="flex items-start gap-2">
                    <CheckCircle2 size={15} className="text-emerald-400 shrink-0 mt-0.5" />
                    <span className={th.text2}>{b}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className={`rounded-2xl border border-rose-500/25 ${th.elevated} divide-y ${th.divide} overflow-hidden`}>
              <div className="px-5 py-3.5 flex items-center gap-2 text-rose-300 text-[14px] font-semibold">
                <ShieldAlert size={16} /> Danger Zone (Requires Typed Confirmation)
              </div>
              {[
                {
                  key: 'AUTO_MERGE_TIER_2',
                  title: 'Tier 2 Auto-Merge',
                  desc: 'Allows automatic merging of low-risk PRs (<=120 lines) ONLY when required GitHub CI checks pass.',
                },
                {
                  key: 'ALLOW_REPO_CREATION',
                  title: 'New Repository Creation (--scaffold-ideas)',
                  desc: 'Allows creating new GitHub repositories from approved ideas. Warning: bootstrap helper pushes to main.',
                },
              ].map((item) => {
                const enabled = Boolean(fieldsByKey[item.key]?.value);
                return (
                  <div key={item.key} className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div>
                      <div className="text-[13.5px] font-medium">
                        {item.title}{' '}
                        <span className={`font-mono-tech text-[11px] ${th.text3}`}>{item.key}</span>
                      </div>
                      <p className={`text-[12.5px] ${th.text3} mt-0.5`}>{item.desc}</p>
                    </div>
                    <button
                      onClick={() => onTriggerDangerToggle(item.key, enabled)}
                      className={`h-8 px-3.5 rounded-full border text-[12px] font-medium shrink-0 ${
                        enabled
                          ? 'bg-rose-500/20 text-rose-300 border-rose-500/35'
                          : `${th.border} ${th.text2}`
                      }`}
                    >
                      {enabled ? 'Enabled (Click to Disable)' : 'Disabled'}
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* TAB 3: SCHEDULE & AUTOMATION */}
        {settingsTab === 'schedule' && (
          <div className="space-y-5">
            {/* Built-In Async UTC Scheduler */}
            <div className={`rounded-2xl border ${th.border} ${th.elevated} p-5 space-y-4`}>
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                  <h2 className="text-[14.5px] font-semibold flex items-center gap-2">
                    <CalendarClock size={16} className={th.accentText} /> Built-In 24/7 Local / VPS Daily Scheduler
                  </h2>
                  <p className={`text-[12.5px] ${th.text3} mt-0.5`}>
                    Runs automatically inside this backend server at your chosen daily time (duplicate-day protected).
                  </p>
                </div>
                <button
                  onClick={() => onPatchConfig('SCHEDULER_ENABLED', !schedEnabled)}
                  className={`h-8 px-3.5 rounded-full border text-[12px] font-medium shrink-0 ${
                    schedEnabled
                      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25'
                      : `${th.border} ${th.text2}`
                  }`}
                >
                  {schedEnabled ? 'Scheduler ON' : 'Scheduler OFF'}
                </button>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-[12.5px]">
                <label className="space-y-1">
                  <span className={th.text2}>Daily Time (Your Local Clock)</span>
                  <input
                    type="time"
                    value={utcHourMinToLocalString(schedHour, schedMinute)}
                    onChange={(e) => {
                      const { utcHour, utcMinute } = localTimeStringToUtc(e.target.value);
                      setConfigDrafts((p) => ({
                        ...p,
                        SCHEDULER_UTC_HOUR: utcHour,
                        SCHEDULER_UTC_MINUTE: utcMinute,
                      }));
                    }}
                    className={`w-full h-9 px-3 rounded-xl border ${th.border} ${th.canvas} font-mono-tech`}
                  />
                  <span className={`block text-[11px] ${th.text3}`}>
                    UTC: {String(schedHour).padStart(2, '0')}:{String(schedMinute).padStart(2, '0')} UTC
                  </span>
                </label>

                <label className="space-y-1">
                  <span className={th.text2}>Scheduled Mode</span>
                  <button
                    type="button"
                    onClick={() =>
                      setConfigDrafts((p) => ({ ...p, SCHEDULED_DRY_RUN: !schedDryRun }))
                    }
                    className={`w-full h-9 px-3 rounded-xl border text-left ${th.border} ${th.canvas}`}
                  >
                    {schedDryRun ? 'Safe Preview (Dry Run)' : 'Live PR Mode'}
                  </button>
                </label>

                <div className="flex items-end">
                  <button
                    type="button"
                    onClick={async () => {
                      await onPatchConfig('SCHEDULER_UTC_HOUR', schedHour);
                      await onPatchConfig('SCHEDULER_UTC_MINUTE', schedMinute);
                      await onPatchConfig('SCHEDULED_DRY_RUN', schedDryRun);
                    }}
                    className={`w-full h-9 px-4 rounded-xl text-[12.5px] font-medium ${th.accentBg}`}
                  >
                    Save Built-in Schedule
                  </button>
                </div>
              </div>
            </div>

            {/* GitHub Actions Cron Workflow */}
            {workflow && (
              <div className={`rounded-2xl border ${th.border} ${th.elevated} p-5 space-y-4`}>
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <h2 className="text-[14.5px] font-semibold flex items-center gap-2">
                      <Cloud size={16} className={th.accentText} /> GitHub Actions Cloud Schedule
                    </h2>
                    <p className={`text-[12.5px] ${th.text3} mt-0.5`}>
                      Updates <code className="font-mono-tech">{workflow.path}</code> (cron:{' '}
                      <code className="font-mono-tech">{workflow.cron}</code>).
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      onClick={onSyncGitHubVars}
                      className={`h-8 px-3 rounded-full border ${th.border} ${th.hover} text-[12px]`}
                    >
                      Sync Repo Variables
                    </button>
                    <button
                      onClick={onTriggerCloudRun}
                      className={`h-8 px-3.5 rounded-full text-[12px] font-medium ${th.accentBg}`}
                    >
                      Trigger Cloud Run
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-[12.5px]">
                  <label className="space-y-1">
                    <span className={th.text2}>Cron Time (Local)</span>
                    <input
                      type="time"
                      value={utcHourMinToLocalString(workflowDraft.utc_hour, workflowDraft.utc_minute)}
                      onChange={(e) => {
                        const { utcHour, utcMinute } = localTimeStringToUtc(e.target.value);
                        setWorkflowDraft((w) => ({ ...w, utc_hour: utcHour, utc_minute: utcMinute }));
                      }}
                      className={`w-full h-9 px-3 rounded-xl border ${th.border} ${th.canvas} font-mono-tech`}
                    />
                  </label>
                  <label className="space-y-1">
                    <span className={th.text2}>Timeout (minutes)</span>
                    <input
                      type="number"
                      min={5}
                      max={60}
                      value={workflowDraft.timeout_minutes}
                      onChange={(e) =>
                        setWorkflowDraft((w) => ({ ...w, timeout_minutes: Number(e.target.value) || 30 }))
                      }
                      className={`w-full h-9 px-3 rounded-xl border ${th.border} ${th.canvas} font-mono-tech`}
                    />
                  </label>
                  <div className="flex items-end">
                    <button
                      onClick={onSaveWorkflow}
                      className={`w-full h-9 px-4 rounded-xl border ${th.border} ${th.hover} text-[12.5px] font-medium`}
                    >
                      Save agent_cron.yml
                    </button>
                  </div>
                </div>

                {workflowSyncResult && (
                  <div className={`p-3 rounded-xl border ${th.border} ${th.canvas} text-[12px] ${th.text2}`}>
                    {workflowSyncResult.ok
                      ? `Synced ${workflowSyncResult.results?.length || 0} variables to ${workflowSyncResult.target_repo}`
                      : workflowSyncResult.error}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* TAB 4: HEALTH, CONFIG & READINESS */}
        {settingsTab === 'diagnostics' && (
          <div className="space-y-5">
            {/* System Check Panel */}
            <div className={`rounded-2xl border ${th.border} ${th.elevated} overflow-hidden`}>
              <div className={`px-5 py-3.5 border-b ${th.border} flex flex-wrap items-center justify-between gap-2`}>
                <div className="flex items-center gap-2 text-[14px] font-semibold">
                  <Database size={15} className={th.accentText} /> Live System Diagnostics
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    onClick={async () => {
                      setChecking(true);
                      await onRunDiagnostic('--check');
                      setChecking(false);
                    }}
                    className={`h-8 px-3 rounded-full text-[12px] font-medium flex items-center gap-1.5 ${th.accentBg}`}
                  >
                    <RefreshCw size={12} className={checking ? 'animate-spin' : ''} /> --check
                  </button>
                  <button
                    onClick={() => onRunDiagnostic('--status')}
                    className={`h-8 px-3 rounded-full border ${th.border} ${th.hover} text-[12px]`}
                  >
                    --status
                  </button>
                  <button
                    onClick={() => onRunDiagnostic('--audit')}
                    className={`h-8 px-3 rounded-full border ${th.border} ${th.hover} text-[12px]`}
                  >
                    --audit
                  </button>
                  <button
                    onClick={onExportEnv}
                    className={`h-8 px-3 rounded-full border ${th.border} ${th.hover} text-[12px] flex items-center gap-1`}
                  >
                    <Copy size={12} /> Export Redacted .env
                  </button>
                </div>
              </div>
              <div className={`grid grid-cols-2 sm:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x ${th.divide} text-[12.5px]`}>
                <div className="p-4">
                  <div className={th.text3}>Database</div>
                  <div className="font-mono-tech font-medium mt-1">
                    {readyProbe?.database ? 'Healthy' : 'Degraded'} ({readyProbe?.backend || statusData?.backend || 'sqlite-wal'})
                  </div>
                </div>
                <div className="p-4">
                  <div className={th.text3}>Docker Sandbox</div>
                  <div className="font-mono-tech font-medium mt-1">
                    {health?.docker_healthy ? 'Online' : 'Offline'}
                  </div>
                </div>
                <div className="p-4">
                  <div className={th.text3}>Opted-in Repos</div>
                  <div className="font-mono-tech font-medium mt-1">
                    {health?.repos_count ?? 0} ({health?.paused_count ?? 0} paused)
                  </div>
                </div>
                <div className="p-4">
                  <div className={th.text3}>Batch Engine</div>
                  <div className="font-mono-tech font-medium mt-1">
                    {readyProbe?.batch_running ? 'Running' : 'Idle'}
                  </div>
                </div>
              </div>
            </div>

            {/* Editable Config Fields with Honest Wiring Status */}
            <div className={`rounded-2xl border ${th.border} ${th.elevated} overflow-hidden`}>
              <div className={`px-5 py-3 border-b ${th.border} flex flex-wrap items-center justify-between gap-2`}>
                <span className="text-[14px] font-semibold">Configuration ({configState.persistence_target})</span>
                <div className="flex flex-wrap gap-1">
                  {[
                    { id: 'core', label: 'Core' },
                    { id: 'sandbox', label: 'Docker' },
                    { id: 'budgets', label: 'Quotas & Locks' },
                    { id: 'notify', label: 'Extra' },
                  ].map((g) => (
                    <button
                      key={g.id}
                      onClick={() => setConfigGroup(g.id)}
                      className={`h-7 px-2.5 rounded-full text-[11.5px] font-medium ${
                        configGroup === g.id ? th.accentSoft : th.text3
                      }`}
                    >
                      {g.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className={`divide-y ${th.divide}`}>
                {groupFields.map((f) => {
                  const val = configDrafts[f.key] ?? f.value;
                  return (
                    <div key={f.key} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono-tech text-[12.5px] font-medium">{f.key}</span>
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-mono-tech ${
                              f.wiring_status === 'WIRED'
                                ? 'bg-emerald-500/15 text-emerald-300'
                                : 'bg-white/[0.06] text-amber-300'
                            }`}
                          >
                            {f.wiring_status}
                          </span>
                        </div>
                        <div className={`text-[12px] ${th.text3} mt-0.5`}>{f.hint}</div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {f.type === 'boolean' ? (
                          <button
                            onClick={() => onPatchConfig(f.key, !Boolean(val))}
                            className={`h-8 px-3 rounded-lg border text-[12px] ${
                              val ? th.accentSoft : `${th.border} ${th.text2}`
                            }`}
                          >
                            {val ? 'True' : 'False'}
                          </button>
                        ) : f.type === 'select' ? (
                          <select
                            value={String(val)}
                            onChange={(e) => onPatchConfig(f.key, e.target.value)}
                            className={`h-8 px-2.5 rounded-lg border ${th.border} ${th.canvas} text-[12px]`}
                          >
                            {(f.options || []).map((opt) => (
                              <option key={opt} value={opt}>
                                {opt}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <>
                            <input
                              type={f.type === 'number' ? 'number' : 'text'}
                              step={f.step || undefined}
                              value={val ?? ''}
                              onChange={(e) =>
                                setConfigDrafts((p) => ({
                                  ...p,
                                  [f.key]: f.type === 'number' ? Number(e.target.value) : e.target.value,
                                }))
                              }
                              className={`w-40 h-8 px-2.5 rounded-lg border ${th.border} ${th.canvas} font-mono-tech text-[12px]`}
                            />
                            <button
                              onClick={() => onPatchConfig(f.key, val)}
                              className={`h-8 px-3 rounded-lg text-[12px] font-medium ${th.accentBg}`}
                            >
                              Save
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* P0 Production Readiness Checklist */}
            <div className={`rounded-2xl border ${th.border} ${th.elevated} overflow-hidden`}>
              <div className={`px-5 py-3.5 border-b ${th.border} flex items-center justify-between`}>
                <span className="text-[14px] font-semibold">Production Readiness Checklist</span>
                <span className={`font-mono-tech text-[12px] ${th.text2}`}>
                  {readiness.done_count}/{readiness.total_count} complete
                </span>
              </div>
              <div className={`divide-y ${th.divide}`}>
                {(readiness.items || []).map((item) => (
                  <button
                    key={item.id}
                    onClick={() => onToggleReadiness(item)}
                    className={`w-full text-left px-5 py-3 ${th.hover} flex items-start gap-3 transition-colors`}
                  >
                    {item.done ? (
                      <CheckSquare size={15} className="text-emerald-400 shrink-0 mt-0.5" />
                    ) : (
                      <Square size={15} className={`${th.text3} shrink-0 mt-0.5`} />
                    )}
                    <div className="min-w-0">
                      <div className={`text-[13px] ${item.done ? `line-through ${th.text3}` : th.text}`}>
                        {item.title}
                      </div>
                      <div className={`text-[11.5px] ${th.text3}`}>{item.detail}</div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
