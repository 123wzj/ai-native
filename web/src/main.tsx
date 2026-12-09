import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Link, NavLink, Route, Routes, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api, message, post, RequestError } from './api';
import type { Game, Job, PlaySession, Role, Stage, User } from './api';
import { Ops } from './ops';
import './style.css';

const stages: Partial<Record<Stage, string>> = {
  plan: '玩法策划', generate: '游戏生成', validate: '运行校验', cover: '生成封面', store: '版本保存',
  review: '策划审查', slice: '首关设计', slice_test: '首关试玩',
  level_plan: '关卡策划', report: '验收报告',
  integrate: '战役验收', repair: '关卡修复', slice_repair: '首关修复',
};
const states: Record<Job['status'], string> = { pending: '等待处理', running: '正在生成', succeeded: '生成完成', failed: '生成失败' };
const dates = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium' });

function Alert({ text }: { text: string }) {
  return text ? <p className="alert" role="alert">{text}</p> : null;
}

function Home() {
  const [games, setGames] = useState<Game[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { api<Game[]>('/api/games').then(setGames).catch(err => setError(message(err))); }, []);
  return <>
    <section className="hero">
      <div className="hero-content"><h1>星屿游戏厅</h1><p>玩一局，或用文字和图片创造自己的游戏。</p>
        <Link className="button primary" to="/create">开始创作 <span aria-hidden="true">↗</span></Link></div>
      <div className="hero-orbit" aria-hidden="true"><i /><b /><em /></div>
    </section>
    <div className="section-title"><h2>发现游戏</h2>{games && <span>{games.length} 款已发布</span>}</div>
    <Alert text={error} />
    {!games && !error && <p role="status" className="muted">正在加载游戏目录…</p>}
    {games?.length === 0 && <p className="panel">还没有已发布的游戏。</p>}
    <div className="catalog">
      {games?.map(game => <article key={game.game_id} className="game-card">
        <Link className="cover" to={`/play/${game.game_id}`} aria-label={`游玩 ${game.title}`}>
          <img src={game.cover_url} alt="" onError={event => { event.currentTarget.style.visibility = 'hidden'; }} />
        </Link>
        <div className="card-content">
          <div className="tags">{game.tags.map(tag => <span key={tag}>{tag}</span>)}</div>
          <h3><Link to={`/play/${game.game_id}`}>{game.title}</Link></h3>
          <p>{game.description}</p>
          <footer><span>{game.author} · {dates.format(new Date(game.published_at))}</span>
            <Link aria-label={`开始游玩 ${game.title}`} to={`/play/${game.game_id}`} className="play-arrow">↗</Link></footer>
        </div>
      </article>)}
    </div>
  </>;
}

function Auth({ onLogin }: { onLogin: (user: User) => void }) {
  const [register, setRegister] = useState(false);
  const [role, setRole] = useState<Role>('creator');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true); setError('');
    try {
      if (register) await post('/api/auth/register', data);
      const user = await post<User>('/api/auth/login', { email: data.email, password: data.password, role });
      onLogin(user); navigate(user.role === 'maintainer' ? '/ops' : user.role === 'creator' ? '/create' : '/');
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }
  return <section className="panel auth" aria-labelledby="auth-title">
    <h1 id="auth-title">{register ? '创建账号' : '登录星屿'}</h1>
    <p className="muted">使用邮箱选择账号角色。</p>
    <form onSubmit={submit}>
      <label>邮箱<input name="email" required type="email" autoComplete="email" maxLength={254} /></label>
      <label>账号角色<select name="role" value={role} onChange={event => setRole(event.target.value as Role)}>
        <option value="player">玩家</option><option value="creator">创作者</option>
        <option value="maintainer">平台维护者</option>
      </select></label>
      {register && role === 'maintainer' && <label>维护者邀请码<input name="invite" type="password"
        required autoComplete="off" maxLength={128}/></label>}
      <label>密码<input name="password" required type="password" minLength={8} maxLength={128}
        autoComplete={register ? 'new-password' : 'current-password'} /></label>
      <Alert text={error} />
      <button className="button primary" disabled={busy}>{busy ? '提交中…' : register ? '注册并登录' : '登录'}</button>
    </form>
    <button className="text-button" onClick={() => { setRegister(!register); setError(''); }}>
      {register ? '已有账号，去登录' : '注册邮箱账号'}
    </button>
  </section>;
}

type BridgeEvent = { source?: string; sessionId?: string; type?: string; summary?: unknown; inputs?: unknown; viewport?: unknown };

function GameFrame({ session }: { session: PlaySession }) {
  const el = useRef<HTMLIFrameElement>(null);
  const loaded = useRef(false);
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [cycle, setCycle] = useState(0);
  useEffect(() => {
    loaded.current = false;
    setState('loading');
    function report(type: 'error' | 'timeout', data: BridgeEvent = {}) {
      const inputs = Array.isArray(data.inputs) ? data.inputs.slice(0, 120) : [];
      const viewport = Array.isArray(data.viewport) && data.viewport.length === 2 ? data.viewport : null;
      const summary = typeof data.summary === 'string' ? data.summary.slice(0, 180) : '游戏运行未响应';
      void post('/api/runtime/events', { event_token: session.event_token, event_id: crypto.randomUUID(),
        type, stage: loaded.current ? 'play' : 'load', summary, inputs, viewport,
        browser: navigator.userAgent.slice(0, 120) }).catch(() => undefined);
    }
    const timer = window.setTimeout(() => { setState('error'); report('timeout'); }, 9000);
    function receive(event: MessageEvent) {
      if (event.source !== el.current?.contentWindow || event.origin !== 'null' || !event.data) return;
      const data = event.data as BridgeEvent;
      if (data.source !== 'ai-native-runtime' || data.sessionId !== session.play_session_id) return;
      if (data.type === 'ready') {
        if (loaded.current) return;
        loaded.current = true; window.clearTimeout(timer);
        void post('/api/runtime/actions', { event_token: session.event_token, action: 'ready' }).catch(() => undefined);
        setState(previous => previous === 'error' ? 'error' : 'ready');
      }
      if (data.type === 'error') { window.clearTimeout(timer); setState('error'); report('error', data); }
    }
    window.addEventListener('message', receive);
    return () => { window.clearTimeout(timer); window.removeEventListener('message', receive); };
  }, [session, cycle]);
  return <div className="runtime">
    <div className="runtime-toolbar"><span>{session.controls}</span>
      <button className="button ghost" type="button" onClick={() => {
        void post('/api/runtime/actions', { event_token: session.event_token, action: 'restart' }).catch(() => undefined);
        setCycle(index => index + 1);
      }}>重新开始</button></div>
    {state === 'loading' && <p className="runtime-state" role="status">正在从对象存储加载游戏…</p>}
    {state === 'error' && <p className="alert" role="alert">游戏加载或运行失败。请重新开始，或<Link to="/">返回首页</Link>。</p>}
    <iframe key={cycle} ref={el} title="游戏运行区" src={session.runtime_url}
      sandbox="allow-scripts" referrerPolicy="no-referrer" />
  </div>;
}

function Play() {
  const { gameId } = useParams();
  const [session, setSession] = useState<PlaySession | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let alive = true;
    api<PlaySession>(`/api/games/${gameId}/play`).then(data => { if (alive) setSession(data); })
      .catch(err => { if (alive) setError(message(err)); });
    return () => { alive = false; };
  }, [gameId]);
  return <>
    <Link to="/" className="back">← 返回首页</Link>
    <h1 className="page-title">{session?.title ?? '游玩'}</h1>
    <Alert text={error} />
    {session ? <GameFrame session={session} /> : !error && <p role="status">正在取得游戏版本…</p>}
  </>;
}

function Create({ user }: { user: User | null }) {
  const [modelMode, setModelMode] = useState('');
  const [prompt, setPrompt] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [search, setSearch] = useSearchParams();
  const jobId = search.get('job') ?? '';
  const setJobId = (id: string) => setSearch(id ? { job: id } : {}, { replace: true });
  const [job, setJob] = useState<Job | null>(null);
  const [preview, setPreview] = useState<PlaySession | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [published, setPublished] = useState(false);
  const inProgress = Boolean(jobId && (!job || ['pending', 'running'].includes(job.status)));
  const draftUrl = useMemo(() => job?.draft ? `/api/games/${job.draft.game_id}/versions/${job.draft.version_id}` : '', [job]);

  useEffect(() => {
    if (user?.role === 'creator') void api<{model_mode: string}>('/api/health')
      .then(health => setModelMode(health.model_mode)).catch(() => undefined);
  }, [user?.role]);

  useEffect(() => {
    if (!jobId || !user) return;
    let alive = true;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const data = await api<Job>(`/api/jobs/${jobId}`);
        if (!alive) return;
        setJob(data); setError('');
        if (data.status === 'pending' || data.status === 'running') timer = window.setTimeout(poll, 2000);
      } catch (err) {
        if (!alive) return;
        setError(message(err));
        if (!(err instanceof RequestError) || err.status >= 500) timer = window.setTimeout(poll, 3500);
        else setJobId('');
      }
    };
    void poll();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [jobId, user]);

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!prompt.trim()) { setError('请填写游戏创意'); return; }
    setBusy(true); setError('');
    try {
      let assetIds: string[] = [];
      if (file) {
        const data = new FormData(); data.append('file', file);
        const asset = await api<{ asset_id: string }>('/api/assets', { method: 'POST', body: data });
        assetIds = [asset.asset_id];
      }
      const result = await post<{ job_id: string }>('/api/jobs', { prompt: prompt.trim(), asset_ids: assetIds });
      setJob(null); setPreview(null); setPublished(false); setJobId(result.job_id);
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  async function act(action: 'preview' | 'publish') {
    setBusy(true); setError('');
    try {
      if (action === 'preview') setPreview(await post<PlaySession>(`${draftUrl}/preview`));
      else { await post(`${draftUrl}/publish`); setPublished(true); }
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  if (user && user.role !== 'creator') return <section className="panel auth"><h1>创作游戏</h1><p>需要创作者账号。</p></section>;
  if (!user) return <section className="panel auth"><h1>创作游戏</h1><p className="muted">登录后可提交创意并发布游戏。</p>
    <Link to="/login" className="button primary">登录或注册</Link></section>;
  return <>
    <h1 className="page-title">创作游戏</h1>
    {modelMode === 'fixture' && <p className="muted">当前使用预置数据演示生成流程。</p>}
    <div className="creation-grid">
      <form className="panel" onSubmit={generate}>
        <label>游戏创意<textarea required maxLength={2000} rows={5} value={prompt}
          placeholder="描述玩法、目标和关卡（例如：不要关卡，驾驶飞船收集星星并躲避陨石）" onChange={event => setPrompt(event.target.value)} /></label>
        <label>素材图片 <small>可选，PNG 或 JPEG，最大 5 MiB</small>
          <input aria-label="素材图片" type="file" accept="image/png,image/jpeg"
            onChange={event => setFile(event.target.files?.[0] ?? null)} /></label>
        <button className="button primary" disabled={busy || inProgress}>{inProgress ? '正在生成…' : '生成游戏'}</button>
      </form>
      <section className="panel progress" aria-live="polite">
        <h2>生成进度</h2>
        {!jobId && <p className="muted">提交创意后，生成步骤会显示在这里。</p>}
        {jobId && !job && <p role="status">正在取得任务状态…</p>}
        {job && <>
          <strong className={`status ${job.status}`}>{states[job.status]}</strong>
          <ol>{job.steps.map(step => <li key={`${step.stage}-${step.attempt}`}>
            <span className="step-name">{stages[step.stage] ?? (step.stage.startsWith('levels_') ? '关卡生成' : step.stage)}{step.attempt > 1 ? ' · 复试' : ''}</span>
            <small className={step.state === 'failed' ? 'failure' : ''}>{step.summary}{step.duration_ms != null ? ` · ${(step.duration_ms / 1000).toFixed(1)} 秒` : ''}</small></li>)}</ol>
          {job.failure && <p className="alert" role="alert">{job.failure.summary}</p>}
          {job.draft && <>{job.draft.cover_url && <img className="draft-cover" src={job.draft.cover_url} alt="生成的游戏封面" />}
            <p className="artifact" title={job.draft.entry_key}>版本产物 · {job.draft.entry_key}</p>
            {job.draft.report_url && <p><a href={job.draft.report_url} target="_blank" rel="noopener noreferrer">查看玩法规格与验收报告 ↗</a></p>}
            <div className="actions"><button type="button" className="button ghost" disabled={busy} onClick={() => act('preview')}>预览游戏</button>
              {published || job.draft.state === 'published'
                ? <Link to={`/play/${job.draft.game_id}`} className="button primary">游玩已发布版本</Link>
                : <button type="button" className="button primary" disabled={busy} onClick={() => act('publish')}>发布游戏</button>}</div></>}
        </>}
        <Alert text={error} />
      </section>
    </div>
    {preview && <section className="preview"><h2>草稿预览</h2><GameFrame session={preview} /></section>}
  </>;
}

function App() {
  const [user, setUser] = useState<User | null>(null);
  const [initialized, setInitialized] = useState(false);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  useEffect(() => {
    api<User>('/api/auth/me').then(setUser).catch(err => {
      if (!(err instanceof RequestError) || err.status !== 401) setError(message(err));
    }).finally(() => setInitialized(true));
  }, []);
  async function logout() {
    try { await post('/api/auth/logout'); setUser(null); navigate('/'); }
    catch (err) { setError(message(err)); }
  }
  return <>
    <header className="site-header"><div className="shell topbar">
      <Link className="brand" to="/"><span className="logo" aria-hidden="true">✦</span><span>星屿</span></Link>
      <nav aria-label="主导航"><NavLink to="/" end>发现</NavLink>{(!user || user.role === 'creator') && <NavLink to="/create">创作</NavLink>}{user?.role === 'maintainer' && <NavLink to="/ops">维护</NavLink>}</nav>
      <div className="identity">{user ? <><span>{user.display_name}</span>
        <button className="text-button" onClick={logout}>退出</button></> : <Link to="/login" className="button ghost">登录</Link>}</div>
    </div></header>
    <main className="shell content"><Alert text={error} /><Routes>
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<Auth onLogin={setUser} />} />
      <Route path="/create" element={initialized ? <Create user={user} /> : <p role="status">正在检查登录状态…</p>} />
      <Route path="/ops/*" element={initialized ? <Ops user={user} /> : <p role="status">正在检查登录状态…</p>} />
      <Route path="/play/:gameId" element={<Play />} />
      <Route path="*" element={<section className="panel"><h1>页面不存在</h1><Link to="/">返回首页</Link></section>} />
    </Routes></main>
  </>;
}

createRoot(document.getElementById('root')!).render(<BrowserRouter><App /></BrowserRouter>);
