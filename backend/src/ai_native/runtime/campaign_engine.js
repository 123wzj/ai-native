(() => {
  'use strict';
  const levels = JSON.parse(document.getElementById('campaign-data').textContent);
  const canvas = document.querySelector('canvas');
  const ctx = canvas.getContext('2d');
  const progress = document.getElementById('progress');
  const status = document.getElementById('status');
  const tile = 40;
  const palettes = {
    copper: ['#171629', '#2b2446', '#765482', '#dd916e'],
    azure: ['#101d35', '#20375b', '#38697e', '#77d9d0'],
    orchid: ['#221732', '#352750', '#825979', '#ed9bd4'],
  };
  const actions = [0, 1, 2, 3, 4, 5]; // wait, right, left, jump, jump-right, jump-left

  function begin(level = 0, shield = 0, score = 0, deaths = 0) {
    return {level, x: 1, y: 7, vy: 0, time: 0, shield, score, deaths, relay: 0,
      collected: 0, stomped: 0, immunity: 0, checkpoint: null, won: false};
  }

  function enemyX([start, end, , period], time) {
    const distance = end - start;
    const offset = Math.floor(time / period) % (distance * 2 || 1);
    return start + Math.min(offset, distance * 2 - offset);
  }

  function bridgeOn(platform, time) {
    return platform.length === 3 || (time + platform[4]) % platform[3] < 8;
  }

  function solid(level, x, y, time) {
    if (y === 8 && level.ground[x]) return true;
    return level.platforms.some(platform => y === platform[1] && x >= platform[0]
      && x < platform[0] + platform[2] && bridgeOn(platform, time));
  }

  function restore(state, death = false) {
    const point = state.checkpoint;
    const reset = begin(state.level, state.shield, state.score, state.deaths + Number(death));
    if (point) Object.assign(reset, point, {checkpoint: point, deaths: state.deaths + Number(death)});
    return reset;
  }

  function step(previous, action) {
    if (previous.won) return previous;
    const level = levels[previous.level];
    const state = {...previous, time: previous.time + 1, immunity: Math.max(0, previous.immunity - 1)};
    const dx = action === 1 || action === 4 ? 1 : action === 2 || action === 5 ? -1 : 0;
    const jump = action >= 3;
    if (jump && solid(level, state.x, state.y + 1, state.time)) state.vy = -2;
    const nextX = Math.max(0, Math.min(level.width - 1, state.x + dx));
    if (!solid(level, nextX, state.y, state.time)) state.x = nextX;
    const vertical = Math.sign(state.vy);
    let falling = false;
    for (let count = 0; count < Math.abs(state.vy); count++) {
      if (solid(level, state.x, state.y + vertical, state.time)) {
        state.vy = 0;
        break;
      }
      state.y += vertical;
      falling ||= vertical === 1;
    }
    if (!solid(level, state.x, state.y + 1, state.time)) state.vy = Math.min(state.vy + 1, 2);
    else if (state.vy >= 0) state.vy = 0;
    if (state.y > 10) return restore(state, true);

    let damaged = level.hazards.some(([x, y]) => state.x === x && state.y === y);
    level.enemies.forEach((enemy, index) => {
      if (state.stomped & (1 << index) || enemyX(enemy, state.time) !== state.x || enemy[2] !== state.y) return;
      if (falling && previous.y < state.y) {
        state.stomped |= (1 << index);
        state.vy = -2;
        state.score += 2;
      } else {
        damaged = true;
      }
    });
    if (damaged && !state.immunity) {
      if (!state.shield) return restore(state, true);
      state.shield = 0;
      state.immunity = 5;
    }

    level.items.forEach(([x, y, kind], index) => {
      if (state.collected & (1 << index) || x !== state.x || y !== state.y) return;
      state.collected |= (1 << index);
      if (kind === 'relay') state.relay++;
      if (kind === 'shield') state.shield = 1;
      if (kind === 'gem') state.score++;
    });
    if (state.y === 7 && level.checkpoints.includes(state.x) && (!state.checkpoint || state.checkpoint.x < state.x)) {
      const {x, y, shield, score, relay, collected, stomped} = state;
      state.checkpoint = {x, y, shield, score, relay, collected, stomped};
    }
    if (state.x >= level.width - 2 && state.y === 7 && state.relay === level.relays) {
      if (state.level === levels.length - 1) return {...state, won: true};
      return begin(state.level + 1, state.shield, state.score, state.deaths);
    }
    return state;
  }

  function search(start, routeType = 'any') {
    const preferShield = routeType === 'shield';
    const level = levels[start.level];
    const estimate = s => s.relay * level.width + s.x - Math.max(0, s.y - 7) * 4
      + (preferShield ? s.shield * 8 + s.score * 2 : -s.shield * 2);
    const route = (path, action) => {
      const result = [action];
      for (let item = path; item && item.parent; item = item.parent) result.push(item.action);
      return result.reverse();
    };
    let beam = [{state: start}];
    for (let frame = 0; frame < level.width * 6 && beam.length; frame++) {
      const candidates = new Map();
      for (const path of beam) {
        for (const action of actions) {
          const state = step(path.state, action);
          if (state.deaths !== start.deaths) continue;
          if (state.won || state.level !== start.level) {
            if (routeType === 'any' || state.shield === Number(preferShield)) return route(path, action);
            continue;
          }
          const key = [state.x, state.y, state.vy, state.relay, state.shield, state.collected,
            state.stomped, state.immunity].join(':');
          if (!candidates.has(key)) candidates.set(key, {state, parent: path, action});
        }
      }
      beam = [...candidates.values()].sort((a, b) => estimate(b.state) - estimate(a.state)).slice(0, 130);
    }
    return null;
  }

  // Deliberately run into a hazard using legal inputs and then re-clear the level.
  function recoveryTrial(start) {
    if (!start.checkpoint) return null;
    for (const action of [1, 2, 0]) {
      let state = start;
      for (let frames = 1; frames <= 26; frames++) {
        const before = state;
        state = step(state, action);
        if (state.won || state.level !== start.level || state.checkpoint !== start.checkpoint) break;
        if (state.deaths === start.deaths) continue;
        const point = start.checkpoint;
        if (state.x !== point.x || state.y !== point.y || state.relay !== point.relay
            || state.shield !== point.shield || state.collected !== point.collected
            || state.score !== point.score) break;
        const replay = search(state);
        if (replay) return {deathFrom: [before.x, before.y], deathInputs: Array(frames).fill(action),
          checkpoint: point, resumeInputs: replay, deaths: state.deaths};
        break;
      }
    }
    return null;
  }

  // Verification replays exactly the same transition function used by keyboard and touch play.
  window.verifyCampaign = () => {
    const runs = [];
    const initial = begin();
    let state = initial;
    let recovery = null;
    const directRoute = search(state, 'direct');
    const shieldRoute = search(state, 'shield');
    if (!directRoute || !shieldRoute) return {runs, failedLevel: 1, error: '首关缺少能分别以有盾和无盾状态完成的路线'};
    const direct = directRoute.reduce(step, initial);
    const shielded = shieldRoute.reduce(step, initial);
    const routes = {direct: {actions: directRoute, shield: direct.shield, enteredLevel: direct.level + 1},
      alternate: {actions: shieldRoute, shield: shielded.shield, enteredLevel: shielded.level + 1}};
    for (let index = 0; index < levels.length; index++) {
      const route = index === 0 ? shieldRoute : search(state);
      if (!route) return {runs, routes, failedLevel: index + 1, error: `第 ${index + 1} 关未找到通关路线`};
      const enteredWithShield = state.shield;
      for (const [frame, action] of route.entries()) {
        const before = state;
        state = step(state, action);
        if (!recovery && state.level === index && state.checkpoint && before.checkpoint !== state.checkpoint) {
          const trial = recoveryTrial(state);
          if (trial) recovery = {level: index + 1, routePrefix: route.slice(0, frame + 1), ...trial};
        }
      }
      runs.push({level: index + 1, actions: route, enteredLevel: state.level + 1, enteredWithShield,
        shield: state.shield, score: state.score, won: state.won});
    }
    if (!state.won) return {runs, routes, failedLevel: levels.length, error: '未进入战役结算'};
    if (levels.length > 1 && !recovery) return {runs, routes, failedLevel: 1, error: '缺少可重放的死亡和检查点恢复路线'};
    return {runs, routes, recovery, won: true};
  };

  let state = begin();
  let displayed = '';
  const pressed = new Set();
  let queuedJump = false;
  const keys = {ArrowLeft: 'left', KeyA: 'left', ArrowRight: 'right', KeyD: 'right',
    ArrowUp: 'jump', KeyW: 'jump', Space: 'jump', KeyR: 'reset'};
  function setKey(key, down) {
    if (key === 'reset') {
      if (down) state = restore(state);
      return;
    }
    if (down) {
      if (key === 'jump' && !pressed.has(key)) queuedJump = true;
      pressed.add(key);
    } else {
      pressed.delete(key);
    }
  }
  window.addEventListener('keydown', event => {
    if (keys[event.code]) {
      event.preventDefault();
      setKey(keys[event.code], true);
    }
  });
  window.addEventListener('keyup', event => setKey(keys[event.code], false));
  window.addEventListener('blur', () => pressed.clear());
  document.querySelectorAll('button[data-control]').forEach(button => {
    const key = button.dataset.control;
    button.addEventListener('pointerdown', event => {
      button.setPointerCapture(event.pointerId);
      setKey(key, true);
    });
    for (const eventName of ['pointerup', 'pointercancel', 'lostpointercapture']) {
      button.addEventListener(eventName, () => setKey(key, false));
    }
    if (key === 'reset') button.addEventListener('click', () => setKey(key, true));
  });
  canvas.addEventListener('pointerdown', () => canvas.focus());

  function draw() {
    const level = levels[state.level];
    const [sky, mountain, ground, trim] = palettes[level.theme];
    const offset = Math.min(Math.max(0, state.x - 5), Math.max(0, level.width - 20)) * tile;
    const at = (x, y, w, h, color) => {
      ctx.fillStyle = color;
      ctx.fillRect(x * tile - offset, y * tile, w * tile, h * tile);
    };
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, 800, 400);
    ctx.fillStyle = trim;
    for (let i = 0; i < 26; i++) ctx.fillRect((i * 117 + 29 - offset / 6 + 1600) % 800, (i * 31) % 215, 2, 2);
    ctx.fillStyle = mountain;
    for (let i = 0; i < 8; i++) {
      const x = (i * 143 - offset / 3 + 1860) % 1000 - 100;
      ctx.beginPath();
      ctx.moveTo(x - 95, 349);
      ctx.lineTo(x + 45, 205 + (i * 19) % 48);
      ctx.lineTo(x + 150, 349);
      ctx.fill();
    }
    level.ground.forEach((cell, x) => {
      if (cell) {
        at(x, 8, 1, 2, ground);
        at(x, 8, 1, 0.1, trim);
      }
    });
    level.platforms.forEach(p => at(p[0], p[1], p[2], 0.28, bridgeOn(p, state.time) ? trim : mountain));
    level.hazards.forEach(([x, y]) => {
      for (let n = 0; n < 3; n++) at(x + n / 3, y + 0.4 + n * 0.06, 0.18, 0.6 - n * 0.06, '#ff777b');
    });
    level.checkpoints.forEach(x => {
      at(x + 0.46, 6, 0.08, 2, trim);
      at(x + 0.53, 6, 0.38, 0.32, state.checkpoint?.x === x ? '#a8fbc3' : ground);
    });
    level.enemies.forEach((enemy, index) => {
      if (state.stomped & (1 << index)) return;
      const x = enemyX(enemy, state.time), y = enemy[2];
      at(x + 0.12, y + 0.45, 0.76, 0.48, '#f07b9b');
      at(x + 0.28, y + 0.52, 0.08, 0.12, '#26142d');
      at(x + 0.63, y + 0.52, 0.08, 0.12, '#26142d');
    });
    level.items.forEach(([x, y, kind], index) => {
      if (state.collected & (1 << index)) return;
      at(x + 0.31, y + 0.26, 0.38, 0.35, kind === 'relay' ? '#ffe173' : kind === 'shield' ? '#7bf5ce' : '#e6a1ff');
    });
    at(level.width - 2, 6.4, 0.85, 1.6, state.relay ? '#9bf7af' : '#cf536a');
    at(state.x + 0.18, state.y + 0.16, 0.64, 0.8, state.shield ? '#7bf5ce' : '#fce6df');
    at(state.x + 0.25, state.y + 0.26, 0.52, 0.23, '#596097');
    const next = `${state.level + 1}/${levels.length} ${level.name} · 晶片 ${state.score} · 护盾 ${state.shield ? '有' : '无'}`;
    if (next !== displayed) {
      progress.textContent = next;
      displayed = next;
    }
    const help = state.won ? '战役完成' : state.relay ? '出口已通电 · ' + level.focus : '收集黄色继电器 · ' + level.focus;
    if (status.textContent !== help) status.textContent = help;
  }

  let previousTick = 0;
  function animate(time) {
    if (time - previousTick > 100) {
      previousTick = time;
      const side = pressed.has('right') ? 1 : pressed.has('left') ? 2 : 0;
      state = step(state, side + (queuedJump ? 3 : 0));
      queuedJump = false;
      draw();
    }
    requestAnimationFrame(animate);
  }
  draw();
  requestAnimationFrame(animate);
})();
