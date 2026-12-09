(() => {
  'use strict';
  const rules = JSON.parse(document.querySelector('#arcade-rules').textContent);
  const root = document.querySelector('main'), canvas = document.querySelector('canvas');
  const ctx = canvas.getContext('2d'), hud = document.querySelector('#hud'), hint = document.querySelector('#hint');
  const tools = document.querySelector('#tools'), cols = 11, cell = 60;
  const dirs = {U: [0,-1], D: [0,1], L: [-1,0], R: [1,0]};
  const types = {bolt: {cost: 3, range: 2.7, damage: 3}, splash: {cost: 5, range: 2.4, damage: 4},
    frost: {cost: 4, range: 2.5, damage: 1}};
  const names = {bolt:'电弧', splash:'溅射', frost:'冰塔'};
  const themes = {defense:['#122032','#1f4354','#587386','#a0e9ff','#fa9f75'],
    salvage:['#10283a','#1a515d','#30777c','#7af8e1','#faab66'],
    puzzle:['#251c35','#4b3a5a','#7c668c','#f5c670','#ae95ff']};
  const palette = themes[rules.genre];
  const locations = (map, glyph) => [...map].flatMap((char, i) => char === glyph ? [i] : []);
  const x = i => i % cols, y = i => Math.floor(i / cols);
  const distance = (a, b) => Math.hypot(x(a)-x(b), y(a)-y(b));
  function move(index, dir) {
    const [dx,dy] = dirs[dir], xx = x(index) + dx, yy = y(index) + dy;
    return xx < 0 || xx >= cols || yy < 0 || yy >= 7 ? -1 : yy*cols + xx;
  }
  function board(index) {
    const spec = rules.boards[index], map = spec.rows.join('');
    const data = {spec, map, start: map.indexOf('P'), exit: map.indexOf('E'), plates: locations(map, 'S'),
      drones: locations(map, 'X'), pads: locations(map, 'T')};
    if (rules.genre === 'defense') {
      data.path = [data.start];
      for (let i = 0; i < 76 && data.path.at(-1) !== data.exit; i++) {
        const next = Object.keys(dirs).map(dir => move(data.path.at(-1), dir))
          .find(tile => tile >= 0 && 'PE~'.includes(map[tile]) && !data.path.includes(tile));
        if (next === undefined) break;
        data.path.push(next);
      }
    }
    return data;
  }
  const boards = rules.boards.map((_, index) => board(index));
  function start(index) {
    const data = boards[index];
    return {index, at:data.start, phase:'playing', turn:0, boxes:locations(data.map,'C'), switchOn:false,
      samples:0, oxygen:Math.max(25, 52 - data.spec.pressure*3), power:3, hits:3,
      towers:[], enemies:[], credits:16 - data.spec.pressure, hp:8, spawned:0, wave:false, kills:0};
  }
  function legal(data, state, tile) {
    return tile >= 0 && data.map[tile] !== '#' && (data.map[tile] !== '|' || state.switchOn);
  }
  function puzzle(state, dir) {
    const data = boards[state.index], tile = move(state.at, dir);
    if (!legal(data, state, tile)) return state;
    const boxes = state.boxes.slice(), box = boxes.indexOf(tile);
    if (box >= 0) {
      const next = move(tile, dir);
      if (!legal(data, state, next) || boxes.includes(next)) return state;
      boxes[box] = next;
    }
    const complete = data.plates.every(place => boxes.includes(place));
    return {...state, at:tile, boxes, switchOn:state.switchOn || data.map[tile] === '!', turn:state.turn+1,
      phase:complete && tile === data.exit ? 'won' : 'playing'};
  }
  function salvage(state, dir, dash) {
    const data = boards[state.index], tile = move(state.at, dir);
    if (!legal(data, state, tile)) return state;
    const next = {...state, turn:state.turn+1, oxygen:state.oxygen-1};
    const far = move(tile,dir), burst = dash && state.power > 0 && legal(data,state,far);
    if (burst) next.power--;
    for (const place of burst ? [tile,far] : [tile]) {
      next.at = place;
      const sample = data.plates.indexOf(place);
      if (sample >= 0) next.samples |= 1 << sample;
      if (data.map[place] === '~') next.oxygen -= 2;
      if (data.map[place] === '!' && state.turn % 2 === 0) next.power = Math.min(3, next.power+1);
      if (!burst && data.drones.some(drone => (state.turn % 3 === 0 ? distance(drone,place) <= 1 : drone === place))) {
        next.hits--;
      }
    }
    if (next.oxygen <= 0 || next.hits <= 0) next.phase = 'lost';
    else if (next.at === data.exit && collected(next) >= data.spec.target) next.phase = 'won';
    return next;
  }
  function collected(state) {
    return state.samples.toString(2).replaceAll('0','').length;
  }
  function place(state, tile, kind) {
    if (!boards[state.index].pads.includes(tile) || state.phase !== 'playing') return state;
    const current = state.towers.find(tower => tower.tile === tile);
    const cost = current ? 4 : types[kind].cost;
    if (state.credits < cost || current?.level === 3) return state;
    const towers = current ? state.towers.map(tower => tower === current ? {...tower, level:tower.level+1} : tower)
      : [...state.towers, {tile, kind, level:1}];
    return {...state, towers, credits:state.credits-cost};
  }
  function defenseTick(state) {
    if (!state.wave || state.phase !== 'playing') return state;
    const data = boards[state.index], next = {...state, turn:state.turn+1};
    const total = 9 + data.spec.pressure * 3;
    const enemies = next.enemies.map(enemy => ({...enemy}));
    if (next.spawned < total && next.turn % 6 === 1) {
      const armor = (next.spawned + 1) % 4 === 0;
      enemies.push({position:0, hp:8 + data.spec.pressure * 3 + (armor ? 12 : 0), slow:0, armor});
      next.spawned++;
    }
    for (const tower of next.towers) {
      const type = types[tower.kind];
      if (next.turn % (tower.kind === 'splash' ? 5 : 3)) continue;
      const inRange = enemies.filter(enemy => enemy.hp > 0 && distance(tower.tile, data.path[Math.floor(enemy.position)])
        <= type.range + 0.2*(tower.level-1));
      if (!inRange.length) continue;
      const target = inRange.reduce((best, item) => item.position > best.position ? item : best);
      if (tower.kind === 'frost') target.slow = 8;
      for (const enemy of inRange) {
        if (enemy === target || (tower.kind === 'splash' && Math.abs(enemy.position-target.position) < 1.5)) {
          enemy.hp -= type.damage * tower.level;
        }
      }
    }
    next.enemies = [];
    for (const enemy of enemies) {
      if (enemy.hp <= 0) { next.kills++; next.credits += enemy.armor ? 3 : 1; continue; }
      enemy.position += (enemy.armor ? 0.23 : 0.37) * (enemy.slow > 0 ? 0.55 : 1);
      enemy.slow--;
      if (enemy.position >= data.path.length-1) next.hp--;
      else next.enemies.push(enemy);
    }
    if (next.hp <= 0) next.phase = 'lost';
    else if (next.spawned === total && !next.enemies.length) {
      next.phase = next.hp >= data.spec.target ? 'won' : 'lost';
    }
    return next;
  }
  function verifyMoves(index) {
    const initial = start(index), data = boards[index], queue = [{state: initial, moves: ''}];
    if (data.spec.solution) {
      let candidate = initial;
      for (const action of data.spec.solution) {
        if (candidate.phase !== 'playing') break;
        const dir = action.toUpperCase();
        candidate = rules.genre === 'puzzle' ? puzzle(candidate,dir) : salvage(candidate,dir,dir !== action);
      }
      if (candidate.phase === 'won') return data.spec.solution;
    }
    const seen = new Set();
    for (let pos = 0; pos < queue.length && pos < 30000 && queue.length < 90000; pos++) {
      const {state, moves} = queue[pos];
      if (state.phase === 'won') return moves;
      for (const dir of Object.keys(dirs)) {
        const choices = rules.genre === 'puzzle' ? [false] : [false,true];
        for (const dash of choices) {
          const next = rules.genre === 'puzzle' ? puzzle(state,dir) : salvage(state,dir,dash);
          if (next === state || next.phase === 'lost') continue;
          if (rules.genre === 'puzzle' && next.boxes.some(tile => {
            if (data.plates.includes(tile)) return false;
            const wall = dir => { const side = move(tile, dir); return side < 0 || data.map[side] === '#'; };
            return (wall('U') || wall('D')) && (wall('L') || wall('R'));
          })) continue;
          const key = rules.genre === 'puzzle'
            ? [next.at, next.boxes.slice().sort((a,b) => a-b), next.switchOn].join(':')
            : [next.at,next.samples,next.hits,next.turn%3,next.power].join(':');
          if (!seen.has(key)) { seen.add(key); queue.push({state:next, moves:moves+(dash ? dir.toLowerCase() : dir)}); }
        }
      }
    }
    return null;
  }
  function defendProof(index) {
    const data = boards[index];
    const ordered = data.pads.slice().sort((a,b) => data.path.filter(tile => distance(b,tile) <= 2.5).length
      - data.path.filter(tile => distance(a,tile) <= 2.5).length);
    for (const strategy of [['splash','bolt','frost','bolt'],['bolt','bolt','bolt','bolt'],['splash','splash','bolt']]) {
      let state = start(index), actions = [];
      for (const [pos, kind] of strategy.entries()) {
        const next = place(state, ordered[pos], kind);
        if (next !== state) { actions.push([0, ordered[pos], kind]); state = next; }
      }
      state.wave = true;
      for (let tick = 1; tick <= 450 && state.phase === 'playing'; tick++) {
        state = defenseTick(state);
        if (tick % 8 === 0) {
          for (const tower of state.towers) {
            const next = place(state, tower.tile, tower.kind);
            if (next !== state) { actions.push([tick,tower.tile,tower.kind]); state = next; }
          }
        }
      }
      if (state.phase === 'won') return {actions, hp:state.hp, kills:state.kills};
    }
    return null;
  }
  window.verifyArcade = () => {
    const runs = [];
    for (let index = 0; index < boards.length; index++) {
      const proof = rules.genre === 'defense' ? defendProof(index) : verifyMoves(index);
      if (!proof) return {passed:false, error:`第 ${index+1} 张地图在验收预算内未找到获胜路径`, runs};
      runs.push({level:index+1, proof});
    }
    return {passed:true, won:true, genre:rules.genre, runs};
  };
  let state = start(0), history = [], chosen = 'bolt', held = false;
  let campaignScore = 0;
  function step(dir) {
    if (state.phase !== 'playing' || rules.genre === 'defense') return;
    const next = rules.genre === 'puzzle' ? puzzle(state,dir) : salvage(state,dir,held);
    if (next !== state && rules.genre === 'puzzle' && history.length < 200) history.push(state);
    state = next;
    draw();
  }
  function reset() { state = start(state.index); history = []; draw(); }
  function advance() {
    if (state.phase === 'won' && state.index + 1 < boards.length) {
      campaignScore += progress();
      state = start(state.index+1); history = []; draw();
    } else if (rules.genre === 'defense' && state.phase === 'playing') { state.wave = true; draw(); }
    else if (state.phase !== 'playing') { campaignScore = 0; state = start(0); history = []; draw(); }
  }
  function progress() {
    if (rules.genre === 'defense') return state.kills;
    if (rules.genre === 'salvage') return collected(state);
    return boards[state.index].plates.filter(tile => state.boxes.includes(tile)).length;
  }
  function rect(tx, ty, w, h, color) { ctx.fillStyle = color; ctx.fillRect(tx,ty,w,h); }
  function circle(tx, ty, radius, color) {
    ctx.fillStyle = color; ctx.beginPath(); ctx.arc(tx,ty,radius,0,Math.PI*2); ctx.fill();
  }
  function draw() {
    const data = boards[state.index];
    for (const [i, glyph] of [...data.map].entries()) {
      const xx = x(i)*cell, yy = y(i)*cell;
      rect(xx,yy,cell,cell,i%2===0 ? palette[0] : '#192335');
      if (glyph === '#') { rect(xx+2,yy+2,56,56,palette[1]); rect(xx+5,yy+6,50,5,palette[2]); }
      if (glyph === '~') { rect(xx,yy,60,60,palette[1]); rect(xx+6,yy+29,48,3,palette[2]); }
      if (glyph === '|') for (let j=10;j<60;j+=12) rect(xx+j,yy+4,4,52,state.switchOn ? palette[1] : palette[4]);
      if (glyph === '!' || glyph === 'T') { rect(xx+9,yy+9,42,42,palette[1]); rect(xx+24,yy+24,12,12,palette[2]); }
      if (glyph === 'E') { rect(xx+12,yy+8,36,44,palette[2]); rect(xx+17,yy+13,26,34,palette[3]); }
      if (glyph === 'S') {
        const used = rules.genre === 'salvage' && (state.samples & (1<<data.plates.indexOf(i)));
        circle(xx+30,yy+30,used ? 5 : 13,used ? palette[2] : palette[3]);
      }
    }
    state.boxes.forEach(tile => {
      const xx=x(tile)*cell, yy=y(tile)*cell;
      rect(xx+11,yy+10,38,39,data.plates.includes(tile) ? palette[3] : palette[4]);
      rect(xx+17,yy+16,26,6,palette[0]); rect(xx+17,yy+34,26,4,palette[1]);
    });
    if (rules.genre !== 'defense') {
      data.drones.forEach(tile => { circle(x(tile)*cell+30,y(tile)*cell+30,18,palette[4]);
        rect(x(tile)*cell+21,y(tile)*cell+26,18,6,palette[0]); });
      const xx=x(state.at)*cell, yy=y(state.at)*cell;
      rect(xx+17,yy+14,26,31,palette[3]); rect(xx+21,yy+20,18,8,palette[0]);
      rect(xx+23,yy+34,14,5,'#fff5ce');
    } else {
      const colors={bolt:'#a5e6ff', splash:'#ff995e', frost:'#c4adff'};
      for (const tower of state.towers) {
        circle(x(tower.tile)*cell+30,y(tower.tile)*cell+30,20,colors[tower.kind]);
        ctx.font='bold 15px system-ui'; ctx.fillStyle=palette[0];
        ctx.fillText(String(tower.level),x(tower.tile)*cell+25,y(tower.tile)*cell+35);
      }
      for (const enemy of state.enemies) {
        const i=Math.floor(enemy.position), tile=data.path[i], next=data.path[i+1], frac=enemy.position-i;
        const xx=(x(tile)+(x(next)-x(tile))*frac)*cell+30, yy=(y(tile)+(y(next)-y(tile))*frac)*cell+30;
        circle(xx,yy,enemy.armor ? 13:10,enemy.slow>0 ? '#c4adff' : palette[4]);
      }
    }
    const stage = rules.stageless ? data.spec.name : `${state.index+1}/${boards.length} ${data.spec.name}`;
    const stats = rules.genre === 'defense' ? `能源 ${state.credits} · 核心 ${state.hp} · 击退 ${state.kills}`
      : rules.genre === 'salvage' ? `样本 ${collected(state)}/${data.spec.target} · 氧气 ${state.oxygen} · 护盾 ${state.hits} · 突进 ${state.power}`
      : `机关板 ${progress()}/${data.plates.length} · ${state.turn} 步`;
    hud.textContent = `${stage} · ${stats}`;
    hint.textContent = state.phase === 'won' ? (state.index+1 === boards.length ? `挑战完成 · 总进度 ${campaignScore+progress()}` : '区域完成，按 Enter 或点击继续')
      : state.phase === 'lost' ? '任务失败，按 R 重试本区域' : `${data.spec.name}正在进行`;
    root.dataset.gamePhase = state.phase;
    root.dataset.gameLevelCount = rules.stageless ? '0' : String(boards.length);
    root.dataset.gameLevel = rules.stageless ? '0' : String(state.index+1);
    root.dataset.gameProgress = String(progress());
  }
  function button(label, action) {
    const node = document.createElement('button'); node.type='button'; node.textContent=label;
    node.addEventListener('click', action); tools.append(node); return node;
  }
  if (rules.genre === 'defense') {
    const controls = Object.keys(types).map(kind => button(`${names[kind]} ${types[kind].cost}`, () => {
      chosen = kind;
      controls.forEach((node,i) => node.setAttribute('aria-pressed', String(Object.keys(types)[i] === kind)));
    }));
    controls[0].setAttribute('aria-pressed','true');
    canvas.addEventListener('pointerdown', event => {
      const bounds=canvas.getBoundingClientRect();
      const xx=Math.floor((event.clientX-bounds.left)*cols/bounds.width), yy=Math.floor((event.clientY-bounds.top)*7/bounds.height);
      state=place(state,yy*cols+xx,chosen); draw(); canvas.focus();
    });
    setInterval(() => { const next=defenseTick(state); if (next!==state) {state=next; draw();} }, 85);
  } else {
    Object.entries({L:'←',U:'↑',D:'↓',R:'→'}).forEach(([dir,label]) => button(label,()=>step(dir)));
    if (rules.genre === 'puzzle') button('撤销',() => { if (history.length) state=history.pop(); draw(); });
    else button('切换突进', () => { held=!held; tools.querySelectorAll('button')[4].setAttribute('aria-pressed',String(held)); });
  }
  button(rules.genre==='defense' ? '开波 / 继续' : '继续', advance);
  button('本关重开', reset);
  canvas.addEventListener('pointerdown', () => canvas.focus());
  window.addEventListener('keydown', event => {
    const dir={ArrowUp:'U',ArrowDown:'D',ArrowLeft:'L',ArrowRight:'R',KeyW:'U',KeyS:'D',KeyA:'L',KeyD:'R'}[event.code];
    if (dir) { event.preventDefault(); step(dir); }
    else if (event.code==='Enter' || (event.code==='Space' && rules.genre==='defense')) {event.preventDefault(); advance();}
    else if (event.code==='Space') {event.preventDefault(); held=true;}
    else if (event.code==='KeyR') reset();
    else if (event.code==='KeyZ' && history.length) { state=history.pop(); draw(); }
  });
  window.addEventListener('keyup', event => { if (event.code==='Space') held=false; });
  window.addEventListener('blur', () => { held=false; });
  draw();
})();
