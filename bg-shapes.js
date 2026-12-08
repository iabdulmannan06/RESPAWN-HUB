/* GSAP animated background: shapes, glow blobs and a scan line.
   Colours come from the CSS variables in style.css, so they follow the theme. */
(function() {
    const layer = document.getElementById('bg-shapes');
    if (!layer || typeof gsap === 'undefined') return;

    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const canHover = window.matchMedia('(pointer: fine)').matches;
    const rand = (min, max) => Math.random() * (max - min) + min;
    const pick = arr => arr[Math.floor(Math.random() * arr.length)];

    const SHAPES = {
        ring: '<circle cx="50" cy="50" r="42" fill="none" stroke-width="1.5"/>',
        hex: '<polygon points="50,6 90,28 90,72 50,94 10,72 10,28" fill="none" stroke-width="1.5"/>',
        tri: '<polygon points="50,8 92,88 8,88" fill="none" stroke-width="1.5"/>',
        square: '<rect x="14" y="14" width="72" height="72" rx="14" fill="none" stroke-width="1.5"/>',
        cross: '<path d="M50 8V92M8 50H92" fill="none" stroke-width="1.5" stroke-linecap="round"/>'
    };

    // Soft glowing colour clouds
    const blobs = [];
    ['purple', 'cyan', 'purple'].forEach((color, i) => {
        const b = document.createElement('div');
        b.className = `bg-blob ${color}`;
        const size = rand(340, 520);
        Object.assign(b.style, {
            width: size + 'px',
            height: size + 'px',
            left: (i * 35 + rand(-10, 10)) + '%',
            top: (i * 30 + rand(-10, 20)) + '%'
        });
        layer.appendChild(b);
        blobs.push(b);
    });

    // Floating outlined shapes
    const count = window.innerWidth < 700 ? 8 : 15;
    const items = [];
    for (let i = 0; i < count; i++) {
        const outer = document.createElement('div');
        const inner = document.createElement('div');
        const depth = rand(0.25, 1); // closer shapes move more with the mouse
        outer.className = `bg-shape ${i % 2 ? 'purple' : 'cyan'}${depth < 0.5 ? ' soft' : ''}`;
        inner.className = 'bg-float';
        inner.innerHTML = `<svg viewBox="0 0 100 100">${SHAPES[pick(Object.keys(SHAPES))]}</svg>`;
        const size = rand(50, 200) * (0.6 + depth * 0.6);
        Object.assign(outer.style, {
            width: size + 'px',
            height: size + 'px',
            left: rand(-5, 95) + '%',
            top: rand(-5, 95) + '%'
        });
        outer.appendChild(inner);
        layer.appendChild(outer);
        items.push({ outer, inner, depth });
    }

    // Scan line that sweeps down the screen
    const scan = document.createElement('div');
    scan.className = 'bg-scan';
    layer.appendChild(scan);

    // Users who prefer less motion get the static background
    if (reduceMotion) return;

    // Entrance
    gsap.from(blobs, { opacity: 0, duration: 2, ease: 'power2.out', stagger: 0.2 });
    gsap.from(items.map(i => i.outer), { opacity: 0, duration: 1.6, ease: 'power2.out', stagger: 0.06 });

    // Blob drift
    blobs.forEach(b => {
        gsap.to(b, {
            x: rand(-120, 120),
            y: rand(-100, 100),
            duration: rand(14, 22),
            ease: 'sine.inOut',
            repeat: -1,
            yoyo: true
        });
    });

    // Shape float, rotate and pulse
    items.forEach(({ inner }) => {
        gsap.to(inner, {
            x: rand(-40, 40),
            y: rand(-40, 40),
            rotation: rand(-140, 140),
            duration: rand(10, 20),
            ease: 'sine.inOut',
            repeat: -1,
            yoyo: true
        });
        gsap.to(inner, {
            scale: rand(0.85, 1.15),
            duration: rand(4, 8),
            ease: 'sine.inOut',
            repeat: -1,
            yoyo: true
        });
    });

    // Scan line
    gsap.fromTo(scan, { y: -200 }, {
        y: () => window.innerHeight + 200,
        duration: 9,
        ease: 'none',
        repeat: -1,
        repeatDelay: 3
    });

    // Mouse parallax on desktop
    if (canHover) {
        const movers = items.map(({ outer, depth }) => ({
            x: gsap.quickTo(outer, 'x', { duration: 1.2, ease: 'power3.out' }),
            y: gsap.quickTo(outer, 'y', { duration: 1.2, ease: 'power3.out' }),
            depth
        }));
        window.addEventListener('pointermove', e => {
            const nx = e.clientX / window.innerWidth - 0.5;
            const ny = e.clientY / window.innerHeight - 0.5;
            movers.forEach(m => { m.x(nx * 80 * m.depth);
                m.y(ny * 80 * m.depth); });
        }, { passive: true });
    }
})();