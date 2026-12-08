/* Respawn Hub pages use the FastAPI client from core.js. */
const $ = id => document.getElementById(id);
const setMsg = (element, text, type = '') => {
    element.classList.remove('error', 'success');
    if (type) element.classList.add(type);
    element.textContent = text;
};

document.addEventListener('DOMContentLoaded', () => {
    if (typeof RH === 'undefined') return;
    if ($('auth-nav-btn')) {
        initNav().catch(error => {
            $('auth-nav-btn').textContent = 'Session unavailable';
            $('auth-nav-btn').title = error.message;
        });
    }
    if ($('booking-app')) initPlayer().catch(error => showPageError($('panel'), error));
    if ($('owner-app')) initOwner().catch(error => showPageError($('booking-list'), error));
});

function showPageError(element, error) {
    element.innerHTML = `<p class="msg error">Unable to load Respawn Hub: ${RH.esc(error.message)}</p>`;
}

/* ---------- landing page navigation ---------- */
async function initNav() {
    const user = await RH.session();
    if (!user) return;
    const button = $('auth-nav-btn');
    button.textContent = 'My Dashboard';
    button.href = user.role === 'admin' ? 'owner.html' : 'home.html';
}

async function makeProfileAvatar(file) {
    const supportedTypes = ['image/jpeg', 'image/png', 'image/webp'];
    if (!supportedTypes.includes(file.type)) {
        throw new Error('Choose a JPEG, PNG, or WebP image.');
    }
    if (file.size > 8 * 1024 * 1024) {
        throw new Error('Choose an image smaller than 8 MB.');
    }

    const objectUrl = URL.createObjectURL(file);
    try {
        const image = new Image();
        await new Promise((resolve, reject) => {
            image.onload = resolve;
            image.onerror = () => reject(new Error('Could not read that image. Choose another file.'));
            image.src = objectUrl;
        });
        if (!image.naturalWidth || !image.naturalHeight ||
            image.naturalWidth > 6000 || image.naturalHeight > 6000 ||
            image.naturalWidth * image.naturalHeight > 40000000) {
            throw new Error('Choose an image with dimensions below 6000 x 6000 pixels.');
        }

        const canvas = document.createElement('canvas');
        const side = 320;
        canvas.width = side;
        canvas.height = side;
        const context = canvas.getContext('2d');
        if (!context) throw new Error('Your browser could not process that image.');
        const cropSize = Math.min(image.naturalWidth, image.naturalHeight);
        const cropX = (image.naturalWidth - cropSize) / 2;
        const cropY = (image.naturalHeight - cropSize) / 2;
        context.fillStyle = '#ffffff';
        context.fillRect(0, 0, side, side);
        context.drawImage(
            image,
            cropX,
            cropY,
            cropSize,
            cropSize,
            0,
            0,
            side,
            side
        );

        for (const quality of [0.8, 0.65, 0.5]) {
            const dataUrl = canvas.toDataURL('image/jpeg', quality);
            const encodedImage = dataUrl.slice(dataUrl.indexOf(',') + 1);
            if (atob(encodedImage).length <= 48000) return dataUrl;
        }
        throw new Error('This image could not be compressed enough. Choose a simpler image.');
    } finally {
        URL.revokeObjectURL(objectUrl);
    }
}

/* ---------- player dashboard ---------- */
async function initPlayer() {
    const user = await RH.guard('player', 'login.html');
    if (!user) return;

    const state = {
        arena: null,
        consoleId: null,
        date: RH.todayStr(),
        hour: null,
        arenas: [],
        consolesByArena: {}
    };
    let flash = null;
    let pendingAvatarData = user.avatar_data || null;
    let avatarProcessing = false;
    let playerLocation = null;
    const keyOf = booking => `${booking.date} ${String(booking.hour).padStart(2, '0')}`;

    function distanceFromPlayer(arena) {
        const toRadians = degrees => degrees * Math.PI / 180;
        const latitudeDelta = toRadians(arena.lat - playerLocation.latitude);
        const longitudeDelta = toRadians(arena.lng - playerLocation.longitude);
        const value = Math.sin(latitudeDelta / 2) ** 2 +
            Math.cos(toRadians(playerLocation.latitude)) *
            Math.cos(toRadians(arena.lat)) *
            Math.sin(longitudeDelta / 2) ** 2;
        return 6371 * 2 * Math.atan2(Math.sqrt(value), Math.sqrt(1 - value));
    }

    function googleMapsDirections(arena) {
        const url = new URL('https://www.google.com/maps/dir/');
        url.searchParams.set('api', '1');
        if (playerLocation) {
            url.searchParams.set('origin', `${playerLocation.latitude},${playerLocation.longitude}`);
        }
        url.searchParams.set('destination', `${arena.lat},${arena.lng}`);
        return url.toString();
    }

    function updateArenaMap() {
        const arena = state.arenas.find(item => item.id === state.arena) || state.arenas[0];
        const frame = $('arena-map');
        const openLink = $('arena-map-open');
        if (!arena) {
            frame.hidden = true;
            openLink.hidden = true;
            $('arena-map-title').textContent = 'No arena locations available';
            return;
        }

        const latitude = Number(arena.lat);
        const longitude = Number(arena.lng);
        if (!Number.isFinite(latitude) || !Number.isFinite(longitude) ||
            latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) {
            throw new Error('An arena has an invalid map location.');
        }
        const mapUrl = new URL('https://www.openstreetmap.org/export/embed.html');
        mapUrl.searchParams.set(
            'bbox',
            `${longitude - 0.01},${latitude - 0.01},${longitude + 0.01},${latitude + 0.01}`
        );
        mapUrl.searchParams.set('layer', 'mapnik');
        mapUrl.searchParams.set('marker', `${latitude},${longitude}`);
        frame.src = mapUrl.toString();
        frame.title = `Map showing ${arena.name}`;
        frame.hidden = false;
        $('arena-map-title').textContent = arena.name;
        openLink.href = googleMapsDirections(arena);
        openLink.hidden = false;
    }

    function renderProfileAvatar() {
        const initials = user.name.trim().split(/\s+/).slice(0, 2)
            .map(part => part.charAt(0).toUpperCase()).join('') || '?';
        $('profile-avatar-fallback').textContent = initials;
        $('profile-nav-initials').textContent = initials;
        $('profile-avatar-preview').hidden = !pendingAvatarData;
        $('profile-nav-avatar').hidden = !pendingAvatarData;
        $('profile-avatar-fallback').hidden = Boolean(pendingAvatarData);
        $('profile-nav-initials').hidden = Boolean(pendingAvatarData);
        $('profile-avatar-remove').disabled = !pendingAvatarData;
        if (pendingAvatarData) {
            $('profile-avatar-preview').src = pendingAvatarData;
            $('profile-nav-avatar').src = pendingAvatarData;
            $('profile-avatar-preview').alt = `${user.name}'s profile picture`;
        } else {
            $('profile-avatar-preview').removeAttribute('src');
            $('profile-nav-avatar').removeAttribute('src');
        }
    }

    function populateProfile() {
        pendingAvatarData = user.avatar_data || null;
        $('profile-name').value = user.name;
        $('profile-email').value = user.email;
        $('profile-area').value = user.area || RH.areas[0];
        const joined = new Date(user.created_at);
        $('profile-joined').textContent = Number.isNaN(joined.getTime())
            ? '—'
            : new Intl.DateTimeFormat(undefined, { year: 'numeric', month: 'long' }).format(joined);
        $('profile-picture').value = '';
        renderProfileAvatar();
    }

    function closeProfile() {
        $('profile-panel').hidden = true;
        $('profile-open').setAttribute('aria-expanded', 'false');
        populateProfile();
        $('profile-password-form').reset();
        setMsg($('profile-message'), '');
        setMsg($('profile-password-message'), '');
    }

    $('who').textContent = user.name;
    $('profile-area').innerHTML = RH.areas.map(area =>
        `<option ${area === user.area ? 'selected' : ''}>${RH.esc(area)}</option>`
    ).join('');
    populateProfile();
    $('logout').onclick = () => {
        RH.logout();
        location.replace('login.html');
    };

    $('player-location-btn').onclick = () => {
        const button = $('player-location-btn');
        if (!navigator.geolocation || !window.isSecureContext) {
            setMsg(
                $('player-location-status'),
                'Current location needs browser support and a secure connection (HTTPS or localhost).',
                'error'
            );
            return;
        }
        button.disabled = true;
        button.textContent = 'Getting location...';
        setMsg($('player-location-status'), 'Waiting for location permission...');
        navigator.geolocation.getCurrentPosition(async position => {
            const { latitude, longitude } = position.coords;
            if (!Number.isFinite(latitude) || !Number.isFinite(longitude) ||
                latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) {
                setMsg($('player-location-status'), 'The browser returned an invalid location.', 'error');
                button.disabled = false;
                button.textContent = playerLocation ? 'Refresh my location' : 'Use my location';
                return;
            }
            playerLocation = { latitude, longitude };
            try {
                await renderArenas();
                setMsg(
                    $('player-location-status'),
                    'Location updated. Distances are sorted nearest first and calculated on this device.',
                    'success'
                );
            } catch (error) {
                setMsg($('player-location-status'), error.message, 'error');
            } finally {
                button.disabled = false;
                button.textContent = 'Refresh my location';
            }
        }, error => {
            const message = error.code === error.PERMISSION_DENIED
                ? 'Location permission was denied. Allow it in your browser settings to find nearby arenas.'
                : error.code === error.TIMEOUT
                    ? 'Location took too long to load. Please try again.'
                    : 'Current location is unavailable. Check your device location settings and try again.';
            setMsg($('player-location-status'), message, 'error');
            button.disabled = false;
            button.textContent = playerLocation ? 'Refresh my location' : 'Use my location';
        }, { enableHighAccuracy: false, maximumAge: 30000, timeout: 12000 });
    };

    $('profile-open').onclick = () => {
        if ($('profile-panel').hidden) {
            populateProfile();
            $('profile-panel').hidden = false;
            $('profile-open').setAttribute('aria-expanded', 'true');
            $('profile-panel').scrollIntoView({ behavior: 'smooth', block: 'start' });
        } else {
            closeProfile();
        }
    };
    $('profile-close').onclick = closeProfile;

    $('profile-picture').addEventListener('change', async event => {
        const file = event.target.files[0];
        if (!file) return;
        const saveButton = $('profile-form').querySelector('button[type="submit"]');
        avatarProcessing = true;
        saveButton.disabled = true;
        try {
            pendingAvatarData = await makeProfileAvatar(file);
            renderProfileAvatar();
            setMsg($('profile-message'), 'Profile photo ready. Save your profile to apply it.', 'success');
        } catch (error) {
            setMsg($('profile-message'), error.message, 'error');
        } finally {
            avatarProcessing = false;
            saveButton.disabled = false;
            event.target.value = '';
        }
    });

    $('profile-avatar-remove').onclick = () => {
        pendingAvatarData = null;
        renderProfileAvatar();
        setMsg($('profile-message'), 'Photo will be removed when you save your profile.');
    };

    $('profile-form').onsubmit = async event => {
        event.preventDefault();
        if (avatarProcessing) return;
        const form = event.target;
        const button = form.querySelector('button[type="submit"]');
        const oldArea = user.area;
        button.disabled = true;
        setMsg($('profile-message'), 'Saving profile...');
        try {
            const updatedUser = await RH.updatePlayerProfile({
                name: form.elements.name.value,
                area: form.elements.area.value,
                avatarData: pendingAvatarData
            });
            Object.assign(user, updatedUser);
            $('who').textContent = user.name;
            populateProfile();
            setMsg($('profile-message'), 'Profile updated.', 'success');
            if (oldArea !== user.area) {
                Object.assign(state, { arena: null, consoleId: null, hour: null });
                flash = null;
                try {
                    await renderArenas();
                    await renderPanel();
                } catch (error) {
                    showPageError($('panel'), error);
                }
            }
        } catch (error) {
            setMsg($('profile-message'), error.message, 'error');
        } finally {
            button.disabled = false;
        }
    };

    $('profile-password-form').onsubmit = async event => {
        event.preventDefault();
        const form = event.target;
        const button = form.querySelector('button[type="submit"]');
        const newPassword = form.elements.new_password.value;
        if (newPassword !== form.elements.confirm_password.value) {
            setMsg($('profile-password-message'), 'New passwords do not match.', 'error');
            return;
        }
        button.disabled = true;
        setMsg($('profile-password-message'), 'Updating password...');
        try {
            await RH.changePlayerPassword({
                currentPassword: form.elements.current_password.value,
                newPassword
            });
            form.reset();
            RH.logout();
            setMsg(
                $('profile-password-message'),
                'Password updated. Please sign in again with your new password.',
                'success'
            );
            window.setTimeout(() => location.replace('login.html'), 1400);
        } catch (error) {
            setMsg($('profile-password-message'), error.message, 'error');
        } finally {
            button.disabled = false;
        }
    };

    $('arena-list').onclick = async event => {
        if (event.target.closest('a')) return;
        const element = event.target.closest('.arena-card');
        if (!element) return;
        Object.assign(state, { arena: element.dataset.id, consoleId: null, hour: null });
        flash = null;
        try {
            await renderArenas();
            await renderPanel();
        } catch (error) {
            showPageError($('panel'), error);
        }
    };

    $('panel').onchange = async event => {
        if (event.target.id === 'cSel') state.consoleId = event.target.value;
        if (event.target.id === 'dSel') state.date = event.target.value || RH.todayStr();
        state.hour = null;
        flash = null;
        try { await renderPanel(); } catch (error) { showPageError($('panel'), error); }
    };

    $('panel').onclick = async event => {
        const slot = event.target.closest('[data-h]');
        if (slot) {
            state.hour = Number(slot.dataset.h);
            flash = null;
            try { await renderPanel(); } catch (error) { showPageError($('panel'), error); }
            return;
        }
        if (event.target.id !== 'book') return;
        try {
            await RH.bookSlot({
                consoleId: state.consoleId,
                date: state.date,
                hour: state.hour
            });
            flash = { ok: true, text: 'Booked! It is listed under My bookings.' };
            state.hour = null;
        } catch (error) {
            flash = { ok: false, text: error.message };
        }
        try {
            await renderPanel();
            await renderMine();
        } catch (error) {
            showPageError($('panel'), error);
        }
    };

    $('my-bookings').onclick = async event => {
        const id = event.target.dataset.cancel;
        if (!id || !confirm('Cancel this booking?')) return;
        try {
            await RH.cancelBooking(id);
            flash = { ok: true, text: 'Booking cancelled.' };
        } catch (error) {
            flash = { ok: false, text: error.message };
        }
        try {
            await renderMine();
            await renderPanel();
        } catch (error) {
            showPageError($('panel'), error);
        }
    };

    async function renderArenas() {
        state.arenas = await RH.arenasNear(user.area);
        if (playerLocation) {
            state.arenas = state.arenas
                .map(arena => ({ ...arena, km: distanceFromPlayer(arena) }))
                .sort((left, right) => left.km - right.km);
        }
        const consoleLists = await Promise.all(state.arenas.map(arena => RH.consolesOf(arena.id)));
        state.consolesByArena = Object.fromEntries(
            state.arenas.map((arena, index) => [arena.id, consoleLists[index]])
        );
        $('near-label').textContent = playerLocation
            ? 'Arenas near your current location, closest first.'
            : `Arenas near ${user.area}, closest first.`;
        $('arena-list').innerHTML = state.arenas.map(arena => {
            const active = state.consolesByArena[arena.id].filter(consoleItem =>
                consoleItem.status === 'active'
            ).length;
            return `<div class="glass arena-card ${state.arena === arena.id ? 'active' : ''}" data-id="${RH.esc(arena.id)}">
        <div class="arena-top"><h3>${RH.esc(arena.name)}</h3><span class="dist">${arena.km.toFixed(1)} km</span></div>
        <p>${RH.esc(arena.address)} · ${active} console${active === 1 ? '' : 's'} available</p>
        <a class="arena-map-link" href="${RH.esc(googleMapsDirections(arena))}" target="_blank" rel="noopener noreferrer">View location and directions</a>
      </div>`;
        }).join('');
        updateArenaMap();
    }

    async function renderPanel() {
        const panel = $('panel');
        if (!state.arena) {
            panel.innerHTML = '<p class="empty">Select an arena to choose a console, date and time.</p>';
            return;
        }
        const arena = state.arenas.find(item => item.id === state.arena);
        if (!arena) {
            state.arena = null;
            panel.innerHTML = '<p class="empty">Select an arena to choose a console, date and time.</p>';
            return;
        }
        const consoles = state.consolesByArena[arena.id] || [];
        const current = consoles.find(item => item.id === state.consoleId) ||
            consoles.find(item => item.status === 'active') || null;
        state.consoleId = current ? current.id : null;
        const taken = current ? await RH.bookedHours(current.id, state.date) : new Set();
        const slots = RH.slotHours().map(hour => ({
            hour,
            off: !current || current.status !== 'active' || taken.has(hour) || RH.isPast(state.date, hour)
        }));
        const selected = slots.find(item => item.hour === state.hour);
        if (selected && selected.off) state.hour = null;
        const note = flash
            ? `<p class="msg ${flash.ok ? 'success' : 'error'}">${RH.esc(flash.text)}</p>`
            : '<p class="msg"></p>';

        panel.innerHTML = `
      <h2>${RH.esc(arena.name)}</h2>
      <div class="field"><label for="cSel">Console</label>
        <select id="cSel">${consoles.map(item => `
          <option value="${RH.esc(item.id)}" ${current && item.id === current.id ? 'selected' : ''} ${item.status !== 'active' ? 'disabled' : ''}>
            ${RH.esc(item.name)} · ${RH.esc(item.type)}${item.status !== 'active' ? ' (maintenance)' : ''}</option>`).join('')}
        </select></div>
      <div class="field"><label for="dSel">Date</label>
        <input type="date" id="dSel" value="${state.date}" min="${RH.todayStr()}" max="${RH.maxDateStr(7)}"></div>
      <div class="field"><label>Time slot</label>
        <div class="slot-grid">${slots.map(item => `
          <button class="slot ${state.hour === item.hour ? 'active' : ''}" data-h="${item.hour}" ${item.off ? 'disabled' : ''}>${RH.slotLabel(item.hour)}</button>`).join('')}
        </div></div>
      <button id="book" class="btn btn-primary btn-block" ${state.hour != null ? '' : 'disabled'}>Confirm booking</button>
      ${note}`;
    }

    async function renderMine() {
        const bookings = await RH.myBookings();
        bookings.sort((left, right) => keyOf(right).localeCompare(keyOf(left)));
        $('my-bookings').innerHTML = bookings.length ? `<table>
      <thead><tr><th>Date</th><th>Slot</th><th>Arena</th><th>Console</th><th>Status</th><th></th></tr></thead>
      <tbody>${bookings.map(booking => {
        const canCancel = booking.status === 'confirmed' && !RH.isPast(booking.date, booking.hour);
        return `<tr>
          <td>${booking.date}</td><td>${RH.slotLabel(booking.hour)}</td>
          <td>${RH.esc(booking.arena_name)}</td>
          <td>${RH.esc(booking.console_name)}</td>
          <td><span class="tag ${booking.status === 'confirmed' ? 'ok' : ''}">${RH.esc(booking.status)}</span></td>
          <td>${canCancel ? `<button class="btn btn-ghost btn-sm" data-cancel="${RH.esc(booking.id)}">Cancel</button>` : ''}</td>
        </tr>`;
      }).join('')}</tbody></table>` : '<p class="empty">No bookings yet.</p>';
    }

    await renderArenas();
    await renderPanel();
    await renderMine();
}

function parseMapCoordinates(value) {
    const makeCoordinates = (latitude, longitude) => {
        const lat = Number(latitude);
        const lng = Number(longitude);
        if (!Number.isFinite(lat) || !Number.isFinite(lng) ||
            lat < -90 || lat > 90 || lng < -180 || lng > 180) {
            return null;
        }
        return { lat, lng };
    };
    const parsePair = text => {
        const match = text.match(/([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)/);
        if (!match) return null;
        return makeCoordinates(match[1], match[2]);
    };

    const input = value.trim();
    const directPair = input.match(/^\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*$/);
    if (directPair) return makeCoordinates(directPair[1], directPair[2]);

    let url;
    try {
        url = new URL(input);
    } catch (_) {
        return null;
    }
    const hostname = url.hostname.toLowerCase();
    const isGoogleMaps = url.protocol === 'https:' &&
        (hostname === 'google.com' || hostname.endsWith('.google.com') ||
            hostname === 'maps.app.goo.gl' ||
            (hostname === 'goo.gl' && url.pathname.startsWith('/maps')));
    if (!isGoogleMaps) return null;

    let decodedUrl = url.href;
    try {
        decodedUrl = decodeURIComponent(decodedUrl);
    } catch (_) {
        // Keep the original URL; the search parameters may still be readable.
    }
    const number = '(-?\\d+(?:\\.\\d+)?)';
    const placeCoordinates = decodedUrl.match(new RegExp(`!3d${number}!4d${number}`, 'i'));
    if (placeCoordinates) return makeCoordinates(placeCoordinates[1], placeCoordinates[2]);

    const reversedPlaceCoordinates = decodedUrl.match(new RegExp(`!2d${number}!3d${number}`, 'i'));
    if (reversedPlaceCoordinates) {
        return makeCoordinates(reversedPlaceCoordinates[2], reversedPlaceCoordinates[1]);
    }

    const mapCenter = decodedUrl.match(new RegExp(`@${number},\\s*${number}`, 'i'));
    if (mapCenter) return makeCoordinates(mapCenter[1], mapCenter[2]);

    for (const key of ['query', 'q', 'll', 'center']) {
        const value = url.searchParams.get(key);
        if (!value) continue;
        const coordinates = parsePair(value);
        if (coordinates) return coordinates;
    }
    return null;
}

function bindOwnerLocationPicker({
    buttonId,
    mapInputId,
    useMapButtonId,
    latitudeId,
    longitudeId,
    submitButtonId,
    statusId,
    formMessageId
}) {
    const currentButton = $(buttonId);
    const mapInput = $(mapInputId);
    const submitButton = $(submitButtonId);
    let requestId = 0;

    function clearLocation() {
        requestId += 1;
        $(latitudeId).value = '';
        $(longitudeId).value = '';
        submitButton.disabled = true;
        currentButton.disabled = false;
        currentButton.textContent = 'Use current location';
    }

    currentButton.onclick = () => {
        clearLocation();
        const activeRequest = requestId;
        mapInput.value = '';
        if (!navigator.geolocation || !window.isSecureContext) {
            setMsg(
                $(statusId),
                'Current location requires browser permission and a secure connection (HTTPS or localhost).',
                'error'
            );
            setMsg(
                $(formMessageId),
                'Current location requires browser permission and a secure connection (HTTPS or localhost).',
                'error'
            );
            return;
        }

        currentButton.disabled = true;
        currentButton.textContent = 'Getting location...';
        setMsg($(statusId), 'Waiting for location permission...');
        navigator.geolocation.getCurrentPosition(
            position => {
                if (activeRequest !== requestId) return;
                $(latitudeId).value = String(position.coords.latitude);
                $(longitudeId).value = String(position.coords.longitude);
                submitButton.disabled = false;
                currentButton.disabled = false;
                currentButton.textContent = 'Refresh location';
                mapInput.value = '';
                setMsg(
                    $(statusId),
                    `Location captured (~${Math.round(position.coords.accuracy)} m).`,
                    'success'
                );
                setMsg($(formMessageId), '');
            },
            error => {
                if (activeRequest !== requestId) return;
                const message = error.code === error.PERMISSION_DENIED
                    ? 'Location permission was denied. Allow access in browser settings and retry.'
                    : error.code === error.POSITION_UNAVAILABLE
                        ? 'Current location is unavailable. Check your device location settings and retry.'
                        : 'Location request timed out. Please try again.';
                currentButton.disabled = false;
                currentButton.textContent = 'Use current location';
                setMsg($(statusId), message, 'error');
            },
            { enableHighAccuracy: true, maximumAge: 0, timeout: 15000 }
        );
    };

    mapInput.addEventListener('input', () => {
        clearLocation();
        setMsg(
            $(statusId),
            mapInput.value.trim()
                ? 'Apply this map link to set the venue location.'
                : 'Location not captured.'
        );
    });

    $(useMapButtonId).onclick = () => {
        clearLocation();
        const coordinates = parseMapCoordinates(mapInput.value);
        if (!coordinates) {
            setMsg(
                $(statusId),
                'Could not read valid coordinates. Paste a Google Maps URL with coordinates or a latitude, longitude pair within the valid ranges.',
                'error'
            );
            return;
        }
        $(latitudeId).value = String(coordinates.lat);
        $(longitudeId).value = String(coordinates.lng);
        submitButton.disabled = false;
        setMsg(
            $(statusId),
            `Google Maps location selected (${coordinates.lat.toFixed(5)}, ${coordinates.lng.toFixed(5)}).`,
            'success'
        );
        setMsg($(formMessageId), '');
    };

    return () => {
        requestId += 1;
        currentButton.disabled = false;
        if (currentButton.textContent === 'Getting location...') {
            currentButton.textContent = 'Use current location';
        }
    };
}

/* ---------- arena owner dashboard ---------- */
async function initOwner() {
    const owner = await RH.guard('admin', 'login.html');
    if (!owner) return;
    let dashboard;
    let calendarDashboard;
    let bookingView = 'list';

    $('owner-who').textContent = owner.name;
    $('owner-today').textContent = new Intl.DateTimeFormat(undefined, {
        weekday: 'long',
        month: 'long',
        day: 'numeric'
    }).format(new Date());
    $('owner-logout').onclick = () => {
        RH.logout();
        location.replace('login.html');
    };

    bindOwnerLocationPicker({
        buttonId: 'owner-location-btn',
        mapInputId: 'owner-map-link',
        useMapButtonId: 'owner-use-map',
        latitudeId: 'owner-lat',
        longitudeId: 'owner-lng',
        submitButtonId: 'owner-create-arena',
        statusId: 'owner-location-status',
        formMessageId: 'owner-setup-msg'
    });
    const cancelProfileLocationRequest = bindOwnerLocationPicker({
        buttonId: 'owner-profile-location-btn',
        mapInputId: 'owner-profile-map-input',
        useMapButtonId: 'owner-profile-use-map',
        latitudeId: 'owner-profile-lat',
        longitudeId: 'owner-profile-lng',
        submitButtonId: 'owner-profile-save',
        statusId: 'owner-profile-location-status',
        formMessageId: 'owner-profile-msg'
    });

    $('owner-arena-form').onsubmit = async event => {
        event.preventDefault();
        const form = event.target;
        const button = form.querySelector('button[type="submit"]');
        const latitude = Number(form.elements.latitude.value);
        const longitude = Number(form.elements.longitude.value);
        if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) {
            setMsg($('owner-setup-msg'), 'Capture your venue location before creating the arena.', 'error');
            return;
        }
        button.disabled = true;
        setMsg($('owner-setup-msg'), 'Creating your arena...');
        try {
            await RH.createOwnerArena({
                name: form.elements.name.value,
                address: form.elements.address.value,
                lat: latitude,
                lng: longitude
            });
            await refresh();
            setMsg($('owner-msg'), 'Your arena is ready. Add your first console to begin.', 'success');
        } catch (error) {
            setMsg($('owner-setup-msg'), error.message, 'error');
        } finally {
            button.disabled = false;
        }
    };

    $('owner-profile-edit-toggle').onclick = () => {
        const form = $('owner-profile-form');
        if (form.hidden) {
            populateArenaProfileForm();
            form.hidden = false;
            $('owner-profile-edit-toggle').textContent = 'Close editor';
            $('owner-profile-edit-toggle').setAttribute('aria-expanded', 'true');
            $('owner-profile-name-input').focus();
            return;
        }
        closeArenaProfileEditor();
        populateArenaProfileForm();
        setMsg($('owner-profile-msg'), '');
    };

    $('owner-profile-cancel').onclick = () => {
        closeArenaProfileEditor();
        populateArenaProfileForm();
        setMsg($('owner-profile-msg'), '');
    };

    $('owner-profile-form').onsubmit = async event => {
        event.preventDefault();
        const form = event.target;
        const button = $('owner-profile-save');
        const latitude = Number(form.elements.latitude.value);
        const longitude = Number(form.elements.longitude.value);
        if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) {
            setMsg($('owner-profile-msg'), 'Choose a valid location before saving your arena details.', 'error');
            return;
        }
        button.disabled = true;
        setMsg($('owner-profile-msg'), 'Saving arena details...');
        try {
            await RH.updateOwnerArena({
                name: form.elements.name.value,
                address: form.elements.address.value,
                lat: latitude,
                lng: longitude
            });
            closeArenaProfileEditor();
            await refresh();
            setMsg($('owner-msg'), 'Arena details updated.', 'success');
        } catch (error) {
            setMsg($('owner-profile-msg'), error.message, 'error');
        } finally {
            button.disabled = false;
        }
    };

    $('owner-refresh').onclick = async event => {
        const button = event.currentTarget;
        button.disabled = true;
        button.textContent = 'Refreshing...';
        try {
            await refresh();
            setMsg($('owner-msg'), 'Dashboard updated.', 'success');
        } catch (error) {
            setMsg($('owner-msg'), error.message, 'error');
        } finally {
            button.disabled = false;
            button.textContent = 'Refresh data';
        }
    };

    $('add-console').onsubmit = async event => {
        event.preventDefault();
        const form = event.target;
        try {
            await RH.addConsole({
                name: form.cname.value,
                type: form.ctype.value
            });
            form.cname.value = '';
            form.ctype.value = '';
            form.closest('details').open = false;
            setMsg($('owner-msg'), 'Console added.', 'success');
            await refresh();
        } catch (error) {
            setMsg($('owner-msg'), error.message, 'error');
        }
    };

    $('console-list').onclick = async event => {
        const addButton = event.target.closest('[data-add-first-console]');
        if (addButton) {
            $('owner-add-details').open = true;
            $('cname').focus();
            return;
        }
        const button = event.target.closest('[data-act]');
        if (!button) return;
        try {
            if (button.dataset.act === 'toggle') {
                const item = dashboard.consoles.find(consoleItem => consoleItem.id === button.dataset.id);
                if (!item) throw new Error('Console not found. Refresh the dashboard and try again.');
                await RH.setConsoleStatus(item.id, item.status === 'active' ? 'maintenance' : 'active');
                setMsg($('owner-msg'), 'Console status updated.', 'success');
            } else if (button.dataset.act === 'del') {
                if (!confirm('Delete this console?')) return;
                await RH.removeConsole(button.dataset.id);
                setMsg($('owner-msg'), 'Console deleted.', 'success');
            }
            await refresh();
        } catch (error) {
            setMsg($('owner-msg'), error.message, 'error');
        }
    };

    $('booking-list').onclick = async event => {
        const button = event.target.closest('[data-cancel]');
        if (!button || !confirm('Cancel this booking?')) return;
        try {
            await RH.cancelOwnerBooking(button.dataset.cancel);
            setMsg($('owner-msg'), 'Booking cancelled.', 'success');
            await refresh();
        } catch (error) {
            setMsg($('owner-msg'), error.message, 'error');
        }
    };

    $('booking-calendar').onclick = event => {
        const dayButton = event.target.closest('[data-calendar-date]');
        if (!dayButton) return;
        $('f-date').value = dayButton.dataset.calendarDate;
        setBookingView('list');
    };

    document.querySelector('.owner-view-switch').onclick = event => {
        const button = event.target.closest('[data-booking-view]');
        if (button) setBookingView(button.dataset.bookingView);
    };

    $('f-date').onchange = () => refresh().catch(error => setMsg($('owner-msg'), error.message, 'error'));
    $('f-status').onchange = () => refresh().catch(error => setMsg($('owner-msg'), error.message, 'error'));
    $('f-clear').onclick = () => {
        $('f-date').value = '';
        $('f-status').value = '';
        refresh().catch(error => setMsg($('owner-msg'), error.message, 'error'));
    };

    function setBookingView(view) {
        bookingView = view === 'calendar' ? 'calendar' : 'list';
        document.querySelectorAll('[data-booking-view]').forEach(button => {
            const active = button.dataset.bookingView === bookingView;
            button.classList.toggle('active', active);
            button.setAttribute('aria-pressed', String(active));
        });
        $('booking-list').hidden = bookingView !== 'list';
        $('booking-calendar').hidden = bookingView !== 'calendar';
        refresh().catch(error => setMsg($('owner-msg'), error.message, 'error'));
    }

    function renderStats() {
        const stats = dashboard.stats;
        const items = [
            { label: 'Arenas', value: stats.arenas, note: 'In your workspace' },
            { label: 'Active consoles', value: stats.active_consoles, note: 'Ready to book' },
            { label: 'Maintenance', value: stats.maintenance_consoles, note: 'Needs attention' },
            { label: 'Bookings today', value: stats.bookings_today, note: 'Confirmed sessions' },
            { label: 'Upcoming', value: stats.upcoming, note: 'Future sessions' },
            { label: 'Players', value: stats.players, note: 'Registered gamers' }
        ];
        $('stats').innerHTML = items.map((item, index) => `
            <article class="glass owner-stat-card owner-stat-${index + 1}">
                <div class="owner-stat-top">
                    <span class="owner-stat-label">${RH.esc(item.label)}</span>
                    <span class="owner-stat-index" aria-hidden="true">0${index + 1}</span>
                </div>
                <strong class="owner-stat-value">${item.value}</strong>
                <span class="owner-stat-note">${RH.esc(item.note)}</span>
            </article>
        `).join('');
    }

    function populateArenaProfileForm() {
        if (!dashboard || !dashboard.arenas.length) return;
        const arena = dashboard.arenas[0];
        const form = $('owner-profile-form');
        form.elements.name.value = arena.name;
        form.elements.address.value = arena.address;
        $('owner-profile-lat').value = String(arena.lat);
        $('owner-profile-lng').value = String(arena.lng);
        $('owner-profile-map-input').value = '';
        $('owner-profile-save').disabled = false;
        setMsg(
            $('owner-profile-location-status'),
            'Current map pin will be kept unless you choose a new location.'
        );
    }

    function closeArenaProfileEditor() {
        cancelProfileLocationRequest();
        $('owner-profile-form').hidden = true;
        $('owner-profile-edit-toggle').textContent = 'Edit arena details';
        $('owner-profile-edit-toggle').setAttribute('aria-expanded', 'false');
    }

    function renderArenaProfile() {
        const arena = dashboard.arenas[0];
        if (!arena) {
            $('owner-arena-profile').hidden = true;
            return;
        }
        $('owner-arena-profile').hidden = false;
        $('owner-profile-name').textContent = arena.name;
        $('owner-profile-area').textContent = `${arena.area} · Arena area`;
        $('owner-profile-address').textContent = arena.address;
        $('owner-profile-view-map').href = `https://www.google.com/maps?q=${arena.lat},${arena.lng}`;
        if ($('owner-profile-form').hidden) populateArenaProfileForm();
    }

    function renderConsoles() {
        $('console-list').innerHTML = dashboard.arenas.map(arena => {
            const consoles = dashboard.consoles.filter(item => item.arena_id === arena.id);
            const cards = consoles.map(item => `
                <article class="owner-console-card">
                    <div class="owner-console-card-top">
                        <span class="owner-console-icon" aria-hidden="true">◈</span>
                        <span class="tag ${item.status === 'active' ? 'ok' : 'bad'}">${item.status === 'active' ? 'Active' : 'Maintenance'}</span>
                    </div>
                    <h3>${RH.esc(item.name)}</h3>
                    <p class="owner-console-type">${RH.esc(item.type)}</p>
                    <p class="owner-console-location">${RH.esc(arena.name)} <span>·</span> ${RH.esc(arena.area)}</p>
                    <div class="owner-console-actions">
                        <button class="btn btn-ghost btn-sm" data-act="toggle" data-id="${RH.esc(item.id)}">${item.status === 'active' ? 'Set maintenance' : 'Activate'}</button>
                        <button class="btn btn-danger btn-sm" data-act="del" data-id="${RH.esc(item.id)}">Delete</button>
                    </div>
                </article>
            `).join('');
            return `<section class="owner-arena-group">
                <div class="owner-arena-heading">
                    <div>
                        <h3>${RH.esc(arena.name)}</h3>
                        <p>${RH.esc(arena.area)} <span>·</span> ${consoles.length} console${consoles.length === 1 ? '' : 's'}</p>
                    </div>
                    <span class="owner-arena-count">${consoles.filter(item => item.status === 'active').length} active</span>
                </div>
                <div class="owner-console-grid">${cards || `
                    <div class="owner-console-empty">
                        <span class="owner-console-icon" aria-hidden="true">◈</span>
                        <div class="owner-console-empty-copy">
                            <strong>No consoles yet</strong>
                            <p>Add an active console so players can book a session at your arena.</p>
                        </div>
                        <button class="btn btn-primary" type="button" data-add-first-console>Add your first console</button>
                    </div>
                `}</div>
            </section>`;
        }).join('');
    }

    function renderBookings() {
        const bookings = dashboard.bookings;
        $('booking-count').textContent = `${bookings.length} reservation${bookings.length === 1 ? '' : 's'}`;
        $('booking-list').innerHTML = bookings.length ? `<table>
      <thead><tr><th>Date</th><th>Slot</th><th>Player</th><th>Arena</th><th>Console</th><th>Status</th><th></th></tr></thead>
      <tbody>${bookings.map(booking => {
        const canCancel = booking.status === 'confirmed' && !RH.isPast(booking.date, booking.hour);
        return `<tr>
          <td><time datetime="${booking.date}">${new Intl.DateTimeFormat(undefined, {
              month: 'short',
              day: 'numeric',
              year: 'numeric'
          }).format(new Date(`${booking.date}T00:00:00`))}</time></td><td>${RH.slotLabel(booking.hour)}</td>
          <td>${RH.esc(booking.player_name)}</td>
          <td>${RH.esc(booking.arena_name)}</td>
          <td>${RH.esc(booking.console_name)}</td>
          <td><span class="tag ${booking.status === 'confirmed' ? 'ok' : 'bad'}">${RH.esc(booking.status)}</span></td>
          <td>${canCancel ? `<button class="btn btn-danger btn-sm" data-cancel="${RH.esc(booking.id)}">Cancel</button>` : ''}</td>
        </tr>`;
      }).join('')}</tbody></table>` : '<p class="empty">No bookings match.</p>';
    }

    function renderCalendar() {
        const selectedDate = $('f-date').value
            ? new Date(`${$('f-date').value}T00:00:00`)
            : new Date();
        selectedDate.setHours(0, 0, 0, 0);
        const days = Array.from({ length: 7 }, (_, index) => {
            const day = new Date(selectedDate);
            day.setDate(day.getDate() + index);
            return day;
        });
        const dateKey = day => {
            const localDay = new Date(day);
            localDay.setMinutes(localDay.getMinutes() - localDay.getTimezoneOffset());
            return localDay.toISOString().slice(0, 10);
        };
        const formatDay = new Intl.DateTimeFormat(undefined, { weekday: 'short' });
        const formatDate = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });
        const events = calendarDashboard ? calendarDashboard.bookings : [];

        $('booking-calendar').innerHTML = days.map(day => {
            const key = dateKey(day);
            const dayBookings = events.filter(booking => booking.date === key);
            const cards = dayBookings.length
                ? dayBookings.slice(0, 4).map(booking => `
                    <div class="owner-calendar-event ${booking.status === 'cancelled' ? 'is-cancelled' : ''}">
                        <strong>${RH.slotLabel(booking.hour)}</strong>
                        <span>${RH.esc(booking.arena_name)}</span>
                        <small>${RH.esc(booking.console_name)}</small>
                    </div>
                `).join('') + (dayBookings.length > 4
                    ? `<span class="owner-calendar-more">+${dayBookings.length - 4} more</span>`
                    : '')
                : '<span class="owner-calendar-empty">No bookings</span>';
            return `<button class="owner-day-card ${key === RH.todayStr() ? 'is-today' : ''}" type="button" data-calendar-date="${key}">
                <span class="owner-day-name">${formatDay.format(day)}</span>
                <strong class="owner-day-date">${formatDate.format(day)}</strong>
                <span class="owner-day-count">${dayBookings.length} booking${dayBookings.length === 1 ? '' : 's'}</span>
                <span class="owner-day-events">${cards}</span>
            </button>`;
        }).join('');
    }

    async function refresh() {
        const requests = [RH.ownerDashboard($('f-date').value, $('f-status').value)];
        if (bookingView === 'calendar') {
            requests.push(RH.ownerDashboard('', $('f-status').value));
        }
        const results = await Promise.all(requests);
        dashboard = results[0];
        calendarDashboard = bookingView === 'calendar' ? results[1] : null;
        const needsArena = dashboard.needs_arena;
        $('owner-arena-setup').hidden = !needsArena;
        $('owner-arena-profile').hidden = needsArena;
        $('owner-overview').hidden = needsArena;
        $('owner-inventory').hidden = needsArena;
        $('owner-bookings').hidden = needsArena;
        document.querySelector('.owner-hero-actions .btn-primary').hidden = needsArena;
        if (needsArena) {
            $('stats').replaceChildren();
            $('console-list').replaceChildren();
            $('booking-list').replaceChildren();
            $('booking-calendar').replaceChildren();
            return;
        }
        renderStats();
        renderArenaProfile();
        renderConsoles();
        renderBookings();
        if (bookingView === 'calendar') renderCalendar();
        $('owner-updated').textContent = `Updated ${new Intl.DateTimeFormat(undefined, {
            hour: 'numeric',
            minute: '2-digit'
        }).format(new Date())}`;
    }

    await refresh();
}

/* ================= ANIMATION HELPERS ================= */

window.addEventListener('scroll', () => {
    const nav = document.querySelector('.navbar');
    if (nav) nav.classList.toggle('scrolled', window.scrollY > 20);
}, { passive: true });

(function initReveal() {
    const targets = document.querySelectorAll('.section-header, .feature-card, .about-text, .step-card');
    if (!targets.length || !('IntersectionObserver' in window)) {
        targets.forEach(element => element.classList.add('visible'));
        return;
    }
    targets.forEach((element, index) => {
        element.classList.add('reveal');
        element.style.transitionDelay = `${(index % 3) * 0.12}s`;
    });
    const observer = new IntersectionObserver(entries => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.classList.add('visible');
                observer.unobserve(entry.target);
            }
        });
    }, { threshold: 0.15 });
    targets.forEach(element => observer.observe(element));
})();

/* ================= OFFERS BAR (gamer dashboard) ================= */

const OFFERS = [
    { arenaId: 'a1', arena: 'Nexus Arena', tag: '-20%', title: 'Morning Warm-up',
        detail: '20% off PS5 and Xbox bookings from 10:00 to 13:00, Monday to Friday.', days: 5 },
    { arenaId: 'a2', arena: 'Pixel Pit', tag: 'FREE HOUR', title: 'Book 3 Hours, Get 1 Free',
        detail: 'Applies to PS4 and PS5 sessions booked in a single visit.', days: 10 },
    { arenaId: 'a3', arena: 'Respawn Lounge', tag: 'DUO', title: 'Duo Night',
        detail: 'Two players book together and split the cost. Available after 19:00.', days: 3 },
    { arenaId: 'a1', arena: 'Nexus Arena', tag: 'LIVE', title: 'Weekend Tournament',
        detail: 'FC 27 bracket every Saturday at 18:00. Entry includes one console slot.', days: 2 },
    { arenaId: 'a3', arena: 'Respawn Lounge', tag: 'STUDENT', title: 'Student Pass',
        detail: 'Show a valid student ID at the desk for 15% off all off-peak bookings.', days: 14 }
];

function offerEndDate(days) {
    const date = new Date();
    date.setDate(date.getDate() + days);
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

function initOffers() {
    const bar = $('offer-bar');
    if (!bar) return;
    const track = $('offer-track');
    const dots = $('offer-dots');
    const interval = 6000;
    let index = 0;
    let timer = null;

    track.innerHTML = OFFERS.map((offer, offerIndex) => `
    <article class="offer-slide ${offerIndex === 0 ? 'active' : ''}">
      <div class="offer-top">
        <span class="offer-tag">${RH.esc(offer.tag)}</span>
        <span class="offer-meta">Ends ${offerEndDate(offer.days)}</span>
      </div>
      <h3>${RH.esc(offer.title)}</h3>
      <p>${RH.esc(offer.detail)}</p>
      <div class="offer-foot">
        <span class="offer-arena">${RH.esc(offer.arena)}</span>
        <button class="btn btn-ghost btn-sm" data-book="${offer.arenaId}">Book now</button>
      </div>
    </article>`).join('');
    dots.innerHTML = OFFERS.map((_, offerIndex) =>
        `<button class="offer-dot ${offerIndex === 0 ? 'on' : ''}" data-i="${offerIndex}" aria-label="Show offer ${offerIndex + 1}"></button>`
    ).join('');

    const slides = track.querySelectorAll('.offer-slide');
    const dotElements = dots.querySelectorAll('.offer-dot');
    function show(next) {
        index = (next + OFFERS.length) % OFFERS.length;
        slides.forEach((slide, itemIndex) => slide.classList.toggle('active', itemIndex === index));
        dotElements.forEach((dot, itemIndex) => dot.classList.toggle('on', itemIndex === index));
    }
    function restartProgress() {
        bar.classList.remove('run');
        void bar.offsetWidth;
        bar.classList.add('run');
    }
    function start() {
        clearInterval(timer);
        restartProgress();
        timer = setInterval(() => { show(index + 1); restartProgress(); }, interval);
    }
    function go(next) { show(next); start(); }

    $('offer-prev').onclick = () => go(index - 1);
    $('offer-next').onclick = () => go(index + 1);
    dots.onclick = event => {
        const dot = event.target.closest('[data-i]');
        if (dot) go(Number(dot.dataset.i));
    };
    track.onclick = event => {
        const button = event.target.closest('[data-book]');
        if (!button) return;
        const arenaCard = document.querySelector(`.arena-card[data-id="${button.dataset.book}"]`);
        if (arenaCard) {
            arenaCard.click();
            arenaCard.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
    };
    bar.addEventListener('mouseenter', () => {
        clearInterval(timer);
        bar.classList.add('paused');
    });
    bar.addEventListener('mouseleave', () => {
        bar.classList.remove('paused');
        start();
    });
    start();
}

document.addEventListener('DOMContentLoaded', initOffers);
