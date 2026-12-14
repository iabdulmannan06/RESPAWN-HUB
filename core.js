/* Respawn Hub API client. Start the FastAPI server before using the app. */
const RH = (() => {
    const API_BASE = location.protocol === 'file:' ? 'http://127.0.0.1:8000/api' : '/api';
    const TOKEN_KEY = 'rh_access_token';
    const AREAS = ['Gulberg', 'DHA', 'Johar Town', 'Model Town', 'Bahria Town'];
    const SLOT_START = 10, SLOT_END = 23;

    const esc = s => String(s).replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
    const token = () => sessionStorage.getItem(TOKEN_KEY) || localStorage.getItem(TOKEN_KEY);

    function clearToken() {
        sessionStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(TOKEN_KEY);
    }

    async function request(path, { method = 'GET', body, auth = true } = {}) {
        const headers = { Accept: 'application/json' };
        if (body !== undefined) headers['Content-Type'] = 'application/json';
        const accessToken = auth ? token() : null;
        if (accessToken) headers.Authorization = `Bearer ${accessToken}`;

        const response = await fetch(`${API_BASE}${path}`, {
            method,
            headers,
            credentials: 'include',
            body: body === undefined ? undefined : JSON.stringify(body)
        });
        if (!response.ok) {
            let detail = `Request failed (${response.status}).`;
            try {
                const payload = await response.json();
                if (typeof payload.detail === 'string') detail = payload.detail;
                else if (Array.isArray(payload.detail)) {
                    detail = payload.detail.map(item => item.msg).join(' ');
                }
            } catch (error) {
                if (!(error instanceof SyntaxError)) throw error;
            }
            throw new Error(detail);
        }
        if (response.status === 204) return null;
        return response.json();
    }

    function storeToken(result) {
        sessionStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(TOKEN_KEY);
        (result.remember ? localStorage : sessionStorage).setItem(TOKEN_KEY, result.access_token);
    }

    async function session() {
        if (!token()) return null;
        try {
            return await request('/auth/me');
        } catch (error) {
            if (error.message === 'Please log in.' || error.message === 'Your session expired. Please log in again.' ||
                error.message === 'Account not found. Please log in again.') {
                clearToken();
                return null;
            }
            throw error;
        }
    }

    async function guard(role, loginUrl) {
        const user = await session();
        if (!user || (role && user.role !== role)) {
            location.replace(loginUrl);
            return null;
        }
        return user;
    }

    return {
        areas: AREAS,
        esc,
        request,
        async startLogin(email, password, role, remember) {
            const result = await request('/auth/login', {
                method: 'POST',
                auth: false,
                body: { email, password, role, remember }
            });
            if (result.access_token) {
                storeToken(result);
                return { user: result.user };
            }
            return result;
        },
        async startRegistration({ name, email, phone, password, area }, role) {
            return request('/auth/register', {
                method: 'POST',
                auth: false,
                body: { name, email, phone, password, area, role }
            });
        },
        async verifyCode(challengeId, code) {
            const result = await request('/auth/verify', {
                method: 'POST',
                auth: false,
                body: { challenge_id: challengeId, code }
            });
            storeToken(result);
            return result.user;
        },
        resendCode(challengeId) {
            return request('/auth/resend', {
                method: 'POST',
                auth: false,
                body: { challenge_id: challengeId }
            });
        },
        session,
        guard,
        logout: clearToken,
        async arenasNear(area) {
            return request(`/arenas?area=${encodeURIComponent(area)}`, { auth: false });
        },
        consolesOf(arenaId) {
            return request(`/arenas/${encodeURIComponent(arenaId)}/consoles`, { auth: false });
        },
        async bookedHours(consoleId, date) {
            const result = await request(
                `/availability?console_id=${encodeURIComponent(consoleId)}&date=${encodeURIComponent(date)}`
            );
            return new Set(result.hours);
        },
        updateArea(area) {
            return request('/profile/area', { method: 'PATCH', body: { area } });
        },
        updatePlayerProfile({ name, area, avatarData }) {
            return request('/profile', {
                method: 'PATCH',
                body: { name, area, avatar_data: avatarData }
            });
        },
        changePlayerPassword({ currentPassword, newPassword }) {
            return request('/profile/password', {
                method: 'PATCH',
                body: { current_password: currentPassword, new_password: newPassword }
            });
        },
        myBookings() {
            return request('/bookings/mine');
        },
        bookSlot({ consoleId, date, hour }) {
            return request('/bookings', {
                method: 'POST',
                body: { console_id: consoleId, date, hour }
            });
        },
        cancelBooking(id) {
            return request(`/bookings/${encodeURIComponent(id)}`, { method: 'DELETE' });
        },
        ownerDashboard(date, status) {
            const params = new URLSearchParams();
            if (date) params.set('date', date);
            if (status) params.set('status', status);
            const query = params.toString();
            return request(`/owner/dashboard${query ? `?${query}` : ''}`);
        },
        createOwnerArena({ name, address, lat, lng }) {
            return request('/owner/arena', {
                method: 'POST',
                body: { name, address, lat, lng }
            });
        },
        updateOwnerArena({ name, address, lat, lng }) {
            return request('/owner/arena', {
                method: 'PATCH',
                body: { name, address, lat, lng }
            });
        },
        addConsole({ name, type }) {
            return request('/owner/consoles', {
                method: 'POST',
                body: { name, type }
            });
        },
        setConsoleStatus(id, status) {
            return request(`/owner/consoles/${encodeURIComponent(id)}`, {
                method: 'PATCH',
                body: { status }
            });
        },
        removeConsole(id) {
            return request(`/owner/consoles/${encodeURIComponent(id)}`, { method: 'DELETE' });
        },
        cancelOwnerBooking(id) {
            return request(`/owner/bookings/${encodeURIComponent(id)}/cancel`, { method: 'POST' });
        },
        todayStr() {
            const date = new Date();
            date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
            return date.toISOString().slice(0, 10);
        },
        maxDateStr(days) {
            const date = new Date();
            date.setDate(date.getDate() + days);
            date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
            return date.toISOString().slice(0, 10);
        },
        isPast(date, hour) {
            return new Date(`${date}T${String(hour).padStart(2, '0')}:00:00`) <= new Date();
        },
        slotHours() {
            return Array.from({ length: SLOT_END - SLOT_START }, (_, index) => SLOT_START + index);
        },
        slotLabel(hour) {
            const pad = value => String(value).padStart(2, '0');
            return `${pad(hour)}:00 – ${pad(hour + 1)}:00`;
        }
    };
})();
