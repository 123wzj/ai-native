import { useCallback, useEffect, useState } from 'react';
import { Link, NavLink, Route, Routes, useSearchParams } from 'react-router-dom';
import { api, message, post } from './api';
import type { User } from './api';

type Task = {
  id: string; status: string; stage: string | null; failure: string | null; retry_job_id: string | null;
};
type Version = {
  id: string; game_id: string; title: string; description: string; tags: string[]; visibility: string;
  state: string; current: boolean; package_target: boolean; content_hold: string | null;
  package_hold_version_id: string | null;
};
type Incident = { id: string; version_id: string; code: string; summary: string; replay_status: string | null };
type TaskQueue = { counts: Record<string, number>; jobs: Task[] };
type PackageQueue = { versions: Version[]; incidents: Incident[] };
type ContentQueue = { games: Version[] };
type Timeline = { action: string; time: string; data: Record<string, unknown> };
type JobDetail = {
  timeline: Timeline[];
  steps: { stage: string; state: string; attempt: number; summary: string; duration_ms?: number | null }[];
  failure: { summary: string } | null;
  retry_of: string | null;
};
type PackageDetail = Version & {
  timeline: Timeline[]; sha256?: string; objects: Record<string, string>; bytes?: Record<string, number>;
};
type Decision = Pick<Version, 'visibility' | 'content_hold' | 'package_hold_version_id'>;

const statusText: Record<string, string> = {
  all: '全部', pending: '等待', running: '运行中', succeeded: '成功', failed: '失败',
  active: '正常', quarantined: '隔离', archived: '归档', published: '已发布', draft: '草稿',
  valid: '产物完整', invalid: '产物校验失败', unavailable: '对象不可读', invalid_key: '对象路径不合法',
  unsafe_content: '内容不安全', manual_review: '待人工复核',
};
const sections = [
  { path: 'content', name: '内容审核', description: '复核游戏内容、处置风险并维护目录信息。' },
  { path: 'packages', name: '异常包', description: '检查异常版本、核对对象存储并复检恢复。' },
  { path: 'tasks', name: '失败任务', description: '查询失败阶段、查看运行日志并登记重试。' },
];

function useOpsData<T>(path: string, interval = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async () => setData(await api<T>(path)), [path]);
  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const result = await api<T>(path);
        if (active) { setData(result); setError(''); }
      } catch (err) {
        if (active) setError(message(err));
      }
    };
    setData(null);
    void load();
    const timer = interval ? window.setInterval(load, interval) : undefined;
    return () => { active = false; window.clearInterval(timer); };
  }, [path, interval]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    setNotice('');
    try { await action(); } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  return { data, error, notice, setNotice, busy, refresh, run };
}

function Feedback({ error, notice, loading }: { error: string; notice: string; loading: boolean }) {
  return <>
    {error && <p className="alert" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {loading && !error && <p role="status">正在读取…</p>}
  </>;
}

function TimelineList({ events }: { events: Timeline[] }) {
  return <>
    <h3>关联审计</h3>
    {events.length === 0 && <p className="muted">暂无关联事件。</p>}
    {events.map((event, index) => <details key={`${event.time}-${index}`}>
      <summary>{event.time} · {event.action}</summary>
      <pre>{JSON.stringify(event, null, 2)}</pre>
    </details>)}
  </>;
}

function ContentWorkspace() {
  const workspace = useOpsData<ContentQueue>('/api/ops/content');
  const [selected, setSelected] = useState<string>();
  const [reason, setReason] = useState<'manual_review' | 'unsafe_content'>('manual_review');
  const game = workspace.data?.games.find(item => item.game_id === selected);

  async function decide(gameId: string, action: 'quarantine' | 'restore') {
    const result = await post<Decision>(`/api/ops/content/${gameId}/decision`, {
      action, reason: action === 'restore' ? 'verified' : reason,
    });
    if (action === 'quarantine') workspace.setNotice('内容隔离已登记。');
    else workspace.setNotice(result.package_hold_version_id ? '内容复核已通过，异常包隔离仍有效。' : '内容隔离已解除。');
    await workspace.refresh();
  }

  return <>
    <h2>内容审核</h2>
    <Feedback {...workspace} loading={!workspace.data} />
    <div className="ops-workspace">
      <section className="panel" aria-label="内容列表">
        {workspace.data?.games.length === 0 && <p className="muted">暂无可审核的游戏。</p>}
        <ul className="ops-list">{workspace.data?.games.map(item => <li key={item.game_id}>
          <button className="text-button" aria-pressed={item.game_id === selected} onClick={() => setSelected(item.game_id)}>
            {item.title}
          </button>
          <small>{statusText[item.state]} · {item.content_hold ? statusText[item.content_hold] : '无内容隔离'}</small>
        </li>)}</ul>
      </section>
      {game && <section className="panel ops-detail" aria-label="内容审核详情">
        <h3>{game.title}</h3>
        <img className="draft-cover ops-cover" src={`/api/ops/content/${game.game_id}/cover`} alt={`${game.title}的审核封面`} />
        <p>{game.description}</p>
        <p className="muted">{game.tags.join(' / ')}</p>
        {game.package_hold_version_id && <p role="note">此作品还有异常包隔离。 <Link to={`/ops/packages?version=${game.package_hold_version_id}`}>查看异常包</Link></p>}
        {game.current && game.visibility === 'active' && <Link to={`/play/${game.game_id}`}>查看公开版本</Link>}
        {game.content_hold && <p>内容状态 · {statusText[game.content_hold]}</p>}
        <div className="actions ops-actions">
          <label>隔离原因 <select value={reason} onChange={event => setReason(event.target.value as typeof reason)}>
            <option value="manual_review">待人工复核</option><option value="unsafe_content">内容不安全</option>
          </select></label>
          <button className="button ghost" disabled={workspace.busy} onClick={() => workspace.run(() => decide(game.game_id, 'quarantine'))}>隔离内容</button>
          {game.content_hold && <button className="button primary" disabled={workspace.busy}
            onClick={() => workspace.run(() => decide(game.game_id, 'restore'))}>确认内容安全并解除</button>}
        </div>
        {game.current && <form className="ops-editor" key={game.game_id} onSubmit={event => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          void workspace.run(async () => {
            await post(`/api/ops/games/${game.game_id}/listing`, {
              title: fields.get('title'), description: fields.get('description'),
              tags: String(fields.get('tags') ?? '').split(/[，,]/).map(tag => tag.trim()).filter(Boolean),
            });
            workspace.setNotice('目录信息已保存。');
            await workspace.refresh();
          });
        }}>
          <label>目录标题<input name="title" required maxLength={120} defaultValue={game.title} /></label>
          <label>目录简介<textarea name="description" required maxLength={280} defaultValue={game.description} /></label>
          <label>标签（逗号分隔）<input name="tags" required maxLength={110} defaultValue={game.tags.join('，')} /></label>
          <button type="submit" disabled={workspace.busy} className="button ghost">保存目录信息</button>
        </form>}
      </section>}
    </div>
  </>;
}

function PackageWorkspace() {
  const workspace = useOpsData<PackageQueue>('/api/ops/packages');
  const [query, setQuery] = useSearchParams();
  const versionId = query.get('version');
  const [detail, setDetail] = useState<PackageDetail | null>(null);
  const [detailError, setDetailError] = useState('');
  const inspect = useCallback(async (id: string) => api<PackageDetail>(`/api/ops/versions/${id}`), []);
  useEffect(() => {
    let active = true;
    setDetail(null);
    setDetailError('');
    if (versionId) void inspect(versionId).then(value => { if (active) setDetail(value); })
      .catch(err => { if (active) setDetailError(message(err)); });
    return () => { active = false; };
  }, [versionId, inspect]);

  function check(id: string) {
    if (versionId === id) {
      setDetailError('');
      void workspace.run(async () => setDetail(await inspect(id)));
    } else setQuery({ version: id });
  }

  async function decide(id: string, action: 'quarantine' | 'restore') {
    const result = await post<Decision>(`/api/ops/packages/${id}/decision`, { action });
    if (action === 'quarantine') workspace.setNotice('版本异常隔离已登记。');
    else workspace.setNotice(result.content_hold ? '异常包复检通过，内容隔离仍有效。' : '异常包复检通过，隔离已解除。');
    setDetail(await inspect(id));
    await workspace.refresh();
  }

  return <>
    <h2>异常包</h2>
    <Feedback {...workspace} loading={!workspace.data} />
    <div className="ops-workspace">
      <div className="ops-column">
        <section className="panel" aria-label="运行异常">
          <h3>运行异常</h3>
          {workspace.data?.incidents.length === 0 && <p className="muted">暂无运行异常。</p>}
          <ul className="ops-list">{workspace.data?.incidents.map(incident => <li key={incident.id}>
            <strong>{incident.code}</strong> · {incident.summary}
            {incident.replay_status && <small>回放 {incident.replay_status}</small>}
            <button className="text-button" disabled={workspace.busy} onClick={() => check(incident.version_id)}>检查异常版本</button>
          </li>)}</ul>
        </section>
        <section className="panel" aria-label="版本与对象存储">
          <h3>版本与对象存储</h3>
          <ul className="ops-list">{workspace.data?.versions.map(version => <li key={version.id}>
            <strong>{version.title}</strong>
            <small>{statusText[version.visibility]} · {version.package_hold_version_id === version.id ? '异常包隔离' : version.id}</small>
            <button className="text-button" disabled={workspace.busy} onClick={() => check(version.id)}>检查产物</button>
          </li>)}</ul>
        </section>
      </div>
      {detailError && <p className="alert" role="alert">{detailError}</p>}
      {detail && detail.id === versionId && <section className="panel ops-detail" aria-label="版本检查详情">
        <h3>{detail.title}</h3>
        <p><strong>{statusText[detail.state] ?? detail.state}</strong></p>
        <p className="artifact">{detail.id}</p>
        {detail.sha256 && <p className="artifact">SHA-256 {detail.sha256}</p>}
        <ul>{Object.entries(detail.objects).map(([name, key]) =>
          <li key={name} className="artifact">{key}{detail.bytes?.[name] ? ` · ${detail.bytes[name]} 字节` : ''}</li>)}</ul>
        {detail.content_hold && <p role="note">此作品还有内容隔离。 <Link to="/ops/content">查看内容审核</Link></p>}
        {detail.visibility !== 'archived' && <div className="actions">
          {detail.package_hold_version_id === detail.id
            ? <button className="button primary" disabled={workspace.busy}
              onClick={() => workspace.run(() => decide(detail.id, 'restore'))}>复检并解除包隔离</button>
            : !detail.package_hold_version_id && detail.package_target && <button className="button ghost" disabled={workspace.busy}
              onClick={() => workspace.run(() => decide(detail.id, 'quarantine'))}>隔离此版本的游戏包</button>}
        </div>}
        <TimelineList events={detail.timeline} />
      </section>}
    </div>
  </>;
}

function TaskWorkspace() {
  const [filter, setFilter] = useState('failed');
  const workspace = useOpsData<TaskQueue>(`/api/ops/tasks?status=${filter}`, 8000);
  const [selected, setSelected] = useState<string>();
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const task = workspace.data?.jobs.find(item => item.id === selected);

  async function show(id: string) {
    const result = await api<JobDetail>(`/api/ops/jobs/${id}`);
    setSelected(id);
    setDetail(result);
  }

  async function retry(id: string) {
    const next = await post<{ job_id: string }>(`/api/ops/jobs/${id}/retry`);
    workspace.setNotice(`重试任务 ${next.job_id} 已登记。`);
    await workspace.refresh();
    await show(id);
  }

  return <>
    <h2>失败任务</h2>
    <Feedback {...workspace} loading={!workspace.data} />
    <div className="ops-workspace">
      <section className="panel" aria-label="生成任务列表">
        <div className="ops-counts">{['all', 'failed', 'pending', 'running', 'succeeded'].map(status =>
          <button className="button ghost" key={status} aria-pressed={filter === status} onClick={() => {
            setFilter(status); setSelected(undefined); setDetail(null);
          }}>{statusText[status]}{status === 'all' ? '' : ` ${workspace.data?.counts[status] ?? 0}`}</button>
        )}</div>
        {workspace.data?.jobs.length === 0 && <p className="muted">{filter === 'failed' ? '暂无失败任务。' : '暂无符合条件的任务。'}</p>}
        <ul className="ops-list">{workspace.data?.jobs.map(item => <li key={item.id}>
          <button className="text-button" disabled={workspace.busy} onClick={() => workspace.run(() => show(item.id))}>{item.id}</button>
          <small>{statusText[item.status]} · {item.stage ?? '入队'} {item.failure ?? ''}</small>
        </li>)}</ul>
      </section>
      {detail && selected && <section className="panel ops-detail" aria-label="任务执行详情">
        <h3>任务执行详情</h3>
        <p className="artifact">{selected}</p>
        {detail.failure && <p className="alert">{detail.failure.summary}</p>}
        {detail.retry_of && <p>来源任务 · {detail.retry_of}</p>}
        {task?.retry_job_id ? <p>已登记重试 · <button className="text-button" disabled={workspace.busy}
          onClick={() => workspace.run(() => show(task.retry_job_id!))}>{task.retry_job_id}</button></p>
          : task?.status === 'failed' && <button className="button primary" disabled={workspace.busy}
            onClick={() => workspace.run(() => retry(task.id))}>创建重试任务</button>}
        {detail.steps.map(step => <p key={`${step.stage}-${step.attempt}`}>
          <strong>{step.stage}</strong> · {statusText[step.state] ?? step.state} · 第 {step.attempt} 次
          {step.duration_ms != null && ` · ${step.duration_ms} ms`} · {step.summary}</p>)}
        <TimelineList events={detail.timeline} />
      </section>}
    </div>
  </>;
}

export function Ops({ user }: { user: User | null }) {
  if (user?.role !== 'maintainer') return <section className="panel auth"><h1>平台维护</h1>
    <p>此页面需要维护者账号。</p><Link to="/login">登录</Link></section>;
  return <>
    <h1 className="page-title">平台维护</h1>
    <nav className="ops-nav" aria-label="维护模块">
      <NavLink className="button ghost" to="/ops" end>总览</NavLink>
      {sections.map(section => <NavLink className="button ghost" to={`/ops/${section.path}`} key={section.path}>{section.name}</NavLink>)}
    </nav>
    <Routes>
      <Route index element={<div className="ops-grid">
        {sections.map(section => <section className="panel" key={section.path}>
          <h2>{section.name}</h2><p>{section.description}</p>
          <Link to={section.path} className="button ghost">进入{section.name}</Link>
        </section>)}
      </div>} />
      <Route path="content" element={<ContentWorkspace />} />
      <Route path="packages" element={<PackageWorkspace />} />
      <Route path="tasks" element={<TaskWorkspace />} />
      <Route path="*" element={<p><Link to="/ops">返回维护总览</Link></p>} />
    </Routes>
  </>;
}
