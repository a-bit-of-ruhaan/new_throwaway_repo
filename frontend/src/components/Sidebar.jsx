import React from 'react';
import {
  BarChart3,
  Cpu,
  FolderGit2,
  GitBranch,
  History,
  MessageSquarePlus,
  PanelLeftClose,
  ShieldCheck,
  Sparkles,
  Terminal,
} from 'lucide-react';
import { friendlyRunHeadline, sidebarDateBucket } from '../utils/uiHelpers';

export default function Sidebar({
  th,
  page,
  setPage,
  runs,
  activeRunId,
  selectedRunId,
  setSelectedRunId,
  setArtifactOpen,
  setSidebarOpen,
  setMobileMenuOpen,
  health,
  statusData,
  consoleOpen,
  setConsoleOpen,
  onNewRun,
}) {
  const navItems = [
    { id: 'workspace', label: 'Run Agent', icon: Sparkles },
    { id: 'changes', label: 'Changes & History', icon: History },
    { id: 'tokens', label: 'Usage & Budgets', icon: BarChart3 },
    { id: 'repos', label: 'Repositories', icon: FolderGit2 },
    { id: 'settings', label: 'Safety & Settings', icon: ShieldCheck },
  ];

  const grouped = ['Today', 'Yesterday', 'Earlier'].map((group) => ({
    group,
    items: runs.filter((r) => sidebarDateBucket(r.timestamp) === group),
  }));

  const dockerOnline = Boolean(health?.docker_healthy);
  const backendType = statusData?.backend === 'postgresql' ? 'PostgreSQL' : 'SQLite WAL';

  return (
    <div className={`h-full flex flex-col ${th.sidebar} ${th.text} select-none`}>
      {/* Brand Row */}
      <div className="h-[54px] px-3.5 flex items-center justify-between shrink-0">
        <button
          onClick={() => {
            onNewRun();
            setMobileMenuOpen(false);
          }}
          className="flex items-center gap-2.5 text-left"
        >
          <div className={`w-7 h-7 rounded-lg flex items-center justify-center ${th.accentSoft} border`}>
            <GitBranch size={14} />
          </div>
          <div>
            <div className="text-[13.5px] font-semibold leading-tight">Repo Maintainer</div>
            <div className={`font-mono-tech text-[10.5px] ${th.text3}`}>
              v{health?.package_version || '0.2.0'}
            </div>
          </div>
        </button>
        <button
          onClick={() => {
            setSidebarOpen(false);
            setMobileMenuOpen(false);
          }}
          className={`p-1.5 rounded-lg ${th.text2} ${th.hover}`}
          title="Collapse sidebar"
        >
          <PanelLeftClose size={16} />
        </button>
      </div>

      {/* + New Agent Run */}
      <div className="px-3 pb-3">
        <button
          onClick={() => {
            onNewRun();
            setMobileMenuOpen(false);
          }}
          className={`w-full h-9 px-3 rounded-xl border ${th.border} ${th.elevated} ${th.hover} flex items-center gap-2 text-[13px] font-medium transition-colors`}
        >
          <MessageSquarePlus size={15} className={th.accentText} />
          <span>New Agent Run</span>
        </button>
      </div>

      {/* 5-Page Navigation */}
      <nav className="px-2 space-y-0.5">
        {navItems.map((item) => {
          const Icon = item.icon;
          const active = page === item.id;
          return (
            <button
              key={item.id}
              onClick={() => {
                setPage(item.id);
                setMobileMenuOpen(false);
              }}
              className={`w-full px-2.5 py-2 rounded-lg flex items-center gap-2.5 text-[13px] transition-colors ${
                active ? `${th.activeNav} font-medium` : `${th.text2} ${th.hover}`
              }`}
            >
              <Icon size={15} className={active ? th.accentText : th.text3} />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      {/* Recent Runs History */}
      <div className="flex-1 overflow-y-auto px-2 mt-5 space-y-4 custom-scroll">
        {runs.length === 0 ? (
          <div className={`px-3 py-4 text-[12px] ${th.text3}`}>
            No runs yet. Start a safe dry-run preview from the workspace.
          </div>
        ) : (
          grouped.map(({ group, items }) => {
            if (items.length === 0) return null;
            return (
              <div key={group}>
                <div className={`px-2.5 pb-1.5 text-[11px] font-medium ${th.text3}`}>{group}</div>
                <div className="space-y-0.5">
                  {items.slice(0, 12).map((r) => {
                    const isCurrent = page === 'workspace' && selectedRunId === r.id;
                    const dotColor =
                      r.outcome === 'RUNNING' || r.id === activeRunId
                        ? 'bg-amber-400 animate-pulse'
                        : r.outcome === 'BLOCKED' || r.outcome === 'FAIL'
                        ? 'bg-rose-400'
                        : r.outcome === 'PASS' || r.outcome === 'DRAFT'
                        ? 'bg-emerald-400'
                        : 'bg-white/30';
                    return (
                      <button
                        key={r.id}
                        onClick={() => {
                          setSelectedRunId(r.id);
                          setPage('workspace');
                          setArtifactOpen(false);
                          setMobileMenuOpen(false);
                        }}
                        className={`w-full text-left px-2.5 py-1.5 rounded-lg text-[12.5px] truncate transition-colors flex items-center gap-2 ${
                          isCurrent ? `${th.activeNav} font-medium` : `${th.text2} ${th.hover}`
                        }`}
                        title={`${r.repo} · ${r.task}`}
                      >
                        <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dotColor}`} />
                        <span className="truncate">{friendlyRunHeadline(r)}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Footer: Live Logs Toggle, Docker Status, Model & DB */}
      <div className={`p-3 border-t ${th.border} space-y-2`}>
        <button
          onClick={() => setConsoleOpen((o) => !o)}
          className={`w-full px-2.5 py-2 rounded-lg border ${th.border} ${th.elevated} ${th.hover} flex items-center justify-between text-[12px] transition-colors`}
        >
          <span className="flex items-center gap-2">
            <Terminal size={13} className={consoleOpen ? th.accentText : th.text3} />
            <span>Live Console</span>
          </span>
          <span className={`text-[10.5px] ${th.text3}`}>{consoleOpen ? 'Hide' : 'Open'}</span>
        </button>

        <div className={`px-2.5 py-1.5 rounded-lg border ${th.border} ${th.canvas} flex items-center justify-between text-[11.5px]`}>
          <span className="flex items-center gap-2">
            <span className={`w-2 h-2 rounded-full ${dockerOnline ? 'bg-emerald-400' : 'bg-rose-400'}`} />
            <span className={th.text2}>{dockerOnline ? 'Docker Ready' : 'Docker Offline'}</span>
          </span>
          <span className={`font-mono-tech text-[10.5px] ${th.text3}`}>{backendType}</span>
        </div>

        <div className={`px-2.5 pt-0.5 flex items-center justify-between text-[11px] font-mono-tech ${th.text3}`}>
          <span className="flex items-center gap-1.5 truncate">
            <Cpu size={12} /> {health?.gemini_model || 'gemini-4-hydrogen'}
          </span>
        </div>
      </div>
    </div>
  );
}
