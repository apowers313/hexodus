// What is wrong with what is on the screen now. Runs inside the page.
export function faultsOfLayout({ zoomed, signIn }: { zoomed: boolean; signIn: boolean }): string[] {
  const out = new Set<string>();
  const [W, H] = [innerWidth, innerHeight];
  const shown = (e: Element) => {
    const r = e.getBoundingClientRect();
    return (
      r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden' && !e.closest('[inert],.sr,.skip')
    );
  };
  const name = (e: Element) => (e.getAttribute('aria-label') ?? e.textContent).trim().slice(0, 40);
  const root = document.documentElement;
  const rem = parseFloat(getComputedStyle(root).fontSize);
  if (root.scrollWidth > W) out.add('the page scrolls sideways');
  if (root.scrollHeight > H + 1) out.add('the document itself scrolls');
  for (const e of document.querySelectorAll('main,.panel,.nav'))
    if (shown(e) && e.scrollWidth > e.clientWidth + 1) out.add(`scrolls sideways: ${e.tagName}.${e.className}`);

  const stop = document.querySelector('#stop');
  if (signIn !== (stop === null)) out.add(signIn ? 'Stop is shown before anybody signed in' : 'Stop is missing');
  if (stop) {
    const r = stop.getBoundingClientRect();
    if (Math.abs(r.right - W) > 0.5 || r.top !== 0 || r.height !== 3 * rem || r.width !== (W < 480 ? 5.25 : 7) * rem)
      out.add(`Stop is not in its place: ${JSON.stringify(r)}`);
    if (stop.textContent !== 'STOP' || stop.getAttribute('aria-label') !== 'Stop') out.add('Stop reads differently');
    for (const x of [0.08, 0.5, 0.92])
      for (const y of [0.08, 0.5, 0.92])
        if (!stop.contains(document.elementFromPoint(r.left + r.width * x, r.top + r.height * y)))
          out.add('Stop is covered');
    for (const d of [4, 9, 15])
      for (let f = 0; f <= 1; f += 0.1)
        for (const [x, y] of [
          [r.left - d, r.top + r.height * f],
          [r.left + r.width * f, r.bottom + d],
        ] as const) {
          const near = document.elementFromPoint(x, y)?.closest('button,a,input');
          // what stands there only tells something: the strip ends at STOP, and the line begins under it
          if (near && near !== stop && !near.matches('.item,.det,.close'))
            out.add(`within ${d} px of Stop: ${name(near)}`);
        }
  }

  const said = [
    root.innerText,
    document.title,
    ...[...document.querySelectorAll('[aria-label]')].map((e) => e.getAttribute('aria-label')),
  ].join('\n');
  for (const wrong of said.match(
    /\b(users?(?! name)|owners?|operators?|admins?|accounts?|roles?|iPad|phones?|ssh|robotctl|sudo|undefined|NaN|null)\b|\[object| -- /gi,
  ) ?? [])
    out.add(`a word that does not belong here: ${wrong}`);

  // a label begins with a capital, but for the robot's own name, a name out of a file, a key, and a unit after its field
  for (const e of document.querySelectorAll('button,[role=tab],th,dt,h1,h2,h3,label,.b'))
    if (
      shown(e) &&
      !e.querySelector('code,kbd') &&
      !(e.firstChild instanceof HTMLInputElement) &&
      !e.closest('.wifi') && // named by others
      /^[a-z]/.test(e.textContent.trim())
    )
      out.add(`begins with a small letter: ${name(e)}`);

  // no box is squeezed: each shows all that it holds, or scrolls
  for (const e of document.querySelectorAll('main *')) {
    if (!shown(e) || e.closest('svg') || !/hidden|clip/.test(getComputedStyle(e).overflowY)) continue;
    if (e.clientHeight && e.scrollHeight > e.clientHeight + 2)
      out.add(`a box is squeezed: ${name(e)} shows ${e.clientHeight} of ${e.scrollHeight}`);
  }

  const finger = matchMedia('(pointer: coarse)').matches;
  const controls = [...document.querySelectorAll('button,a,input')].filter(shown);
  for (const e of controls) {
    // a tick is pressed with its label
    const r = (
      (e.matches('[type=checkbox],[type=radio]') && e.closest('label')) ||
      (e.matches('.t .press button') && e.closest('tr')) || // the whole row is pressed
      e
    ).getBoundingClientRect();
    // a link in the middle of a sentence is as high as its line; what is pressed in a drawing stands in the list beside it
    // too
    const small = e.matches('p a, li a, .hit');
    const least =
      e.id === 'stop'
        ? 47.5
        : e.matches('.mv')
          ? 43.5
          : e.matches('.hold') || (finger && !small && e.closest('.home,.msg,.panel,#pop,.tall'))
            ? 43.5 // it acts on the robot, or stands where that is asked
            : e.matches('p a, li a')
              ? 0
              : finger && !small
                ? 28
                : 24;
    if (r.width < least || r.height < least)
      out.add(`${r.width.toFixed(0)} x ${r.height.toFixed(0)} is too small a target: ${name(e)}`);
    const [x, y] = [r.left + r.width / 2, r.top + r.height / 2];
    if (x < 0 || y < 0 || x > W || y > H) continue;
    const pane = e.closest('main,.panel,.nav')?.getBoundingClientRect();
    if (pane && (y < pane.top || y > pane.bottom)) continue;
    const top = document.elementFromPoint(x, y)?.closest('button,a,input');
    if (top && top !== e && !e.matches('.hit,.rowlink') && !top.closest('#pop'))
      out.add(`${name(top)} lies over ${name(e)}`);
  }
  const movers = controls.filter((e) => e.matches('.mv,.hold,.cancel'));
  movers.forEach((a, i) => {
    for (const b of movers.slice(i + 1)) {
      const [p, q] = [a.getBoundingClientRect(), b.getBoundingClientRect()];
      const gap = Math.max(p.left - q.right, q.left - p.right, p.top - q.bottom, q.top - p.bottom);
      if (gap < 3.5) out.add(`motion controls ${gap.toFixed(0)} px apart: ${name(a)} / ${name(b)}`);
    }
  });

  // every text inside the boxes that clip it, and no text over another
  const texts: [string, Element, DOMRect][] = [];
  const sizes = new Map<string, string>();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = walker.nextNode(); t; t = walker.nextNode()) {
    const e = t.parentElement;
    const text = t.nodeValue?.trim().slice(0, 40);
    if (!text || !e || !shown(e) || e.closest('script,style,noscript')) continue;
    const range = document.createRange();
    range.selectNodeContents(t);
    // a word stands on one line; only what people or files name may be longer than its place
    if (!e.closest('code,svg,.newkey'))
      for (const word of (t.nodeValue ?? '').matchAll(/[A-Za-z]{3,}/g)) {
        range.setStart(t, word.index);
        range.setEnd(t, word.index + word[0].length);
        const [first, ...rest] = [...range.getClientRects()].filter((r) => r.width > 0);
        if (first && rest.some((r) => r.top > first.top + 2)) out.add(`a word is broken: ${word[0]} in ${text}`);
      }
    range.selectNodeContents(t);
    next: for (const r of range.getClientRects()) {
      if (r.width <= 1) continue;
      for (let p: Element | null = e; p && p !== root; p = p.parentElement) {
        const s = getComputedStyle(p);
        if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
        const b = p.getBoundingClientRect();
        const scrolls = /auto|scroll/.test(s.overflowY + s.overflowX) || (zoomed && p.matches('.tablebox'));
        if (p.matches('.pan header > b')) continue next; // it is cut before a sign beside it is
        if (r.left < b.left - 1 || r.right > b.right + 1) {
          if (!scrolls) out.add(`cut at the side: ${text}`);
          else continue next;
        }
        if (r.top < b.top - 2 || r.bottom > b.bottom + 2) {
          if (!scrolls) out.add(`cut at the top or bottom: ${text}`);
          else continue next;
        }
      }
      if (r.right > W || r.left < 0) out.add(`off the screen: ${text}`);
      texts.push([text, e, r]);
      // STOP and the strip are larger, and so is a field under a finger; a picture scales its own text
      if (!e.closest('#stop,.bar,svg,input,select,textarea')) sizes.set(getComputedStyle(e).fontSize, text);
    }
  }
  if (sizes.size > 4) out.add(`${sizes.size} sizes of text: ${[...sizes].map((s) => s.join(' ')).join(', ')}`);
  const layer = (e: Element) => e.closest('#pop,.panel,.notlive,.toast,.vnote,.pan');
  texts.forEach(([a, ea, p], i) => {
    for (const [b, eb, q] of texts.slice(i + 1)) {
      if (layer(ea) !== layer(eb)) continue;
      if (zoomed && ea.closest('.lidarmap') && eb.closest('.lidarmap')) continue; // there the map has no free place
      const x = Math.min(p.right, q.right) - Math.max(p.left, q.left);
      const y = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
      if (x > 2 && y > 4) out.add(`text over text: ${a} / ${b}`);
    }
  });
  const home = document.querySelector('.home');
  if (home && !zoomed) {
    const main = document.querySelector('main');
    if (main && main.scrollHeight > main.clientHeight + 1) out.add('Home scrolls');
    // on Home everything lies over the picture, and nothing over each other
    const boxes = ['.bar', '#stop', '.msg', '.pan', '.panchip', '.vnote', '.toast', '.stick .reach', '.stick .name', '.group', '.rows > div:not(.foot) > *', '.foot', '.stop2']
      .flatMap((what) => [...document.querySelectorAll(what)].filter(shown).map((e) => [what, e.getBoundingClientRect()] as const)); // prettier-ignore
    boxes.forEach(([a, p], i) => {
      // a joystick may be reached for from beyond the edge
      if (a !== '.stick .reach' && (p.left < -0.5 || p.top < -0.5 || p.right > W + 0.5 || p.bottom > H + 0.5))
        out.add(`cut off by the window: ${a}`);
      for (const [b, q] of boxes.slice(i + 1)) {
        const gap = Math.max(p.left - q.right, q.left - p.right, p.top - q.bottom, q.top - p.bottom);
        if (gap < -1) out.add(`${a} overlaps ${b}`);
        if (a === '.stick .reach' && b === a && gap < 16) out.add(`two joysticks ${gap.toFixed(0)} px apart`);
      }
    });
    // however small a panel is, its title has its buttons whole
    for (const pan of document.querySelectorAll('.pan')) {
      const p = pan.getBoundingClientRect();
      const buttons = [...pan.querySelectorAll('header button')].map((b) => b.getBoundingClientRect());
      if (buttons.length < 2 || buttons.some((b) => b.left < p.left - 0.5 || b.right > p.right + 0.5))
        out.add(`a button in the title of ${pan.getAttribute('aria-label') ?? ''} is cut off`);
    }
    // the distance of the nearest thing stands whole on the map, under nothing
    const plate = document.querySelector('.home .l-plate');
    if (plate && !document.querySelector('#pop')) {
      const r = plate.getBoundingClientRect();
      // 3 px in: its corners are round, and Firefox counts its outline to its box
      for (const [x, y] of [[r.left + 3, r.top + 3], [r.right - 3, r.top + 3], [r.left + 3, r.bottom - 3], [r.right - 3, r.bottom - 3]] as const)
        if (!document.elementFromPoint(x, y)?.closest('.l-plate, .l-dist')) out.add('the distance on the map is cut off or covered');
    } // prettier-ignore
    // while the robot can be driven the middle of the picture is in view
    const seen = document.querySelector('.home .aim')?.getBoundingClientRect();
    if (seen && !home.querySelector('.waits') && !document.querySelector('#pop')) {
      const top = document.elementFromPoint(seen.left + seen.width / 2, seen.top + seen.height / 2);
      if (top?.closest('.pan, .panchip, .group, .rows, .next, .vnote')) out.add('the middle of the picture is covered');
    }
  }
  return [...out];
}
