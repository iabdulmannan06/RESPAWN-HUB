/* Login and sign-up use the FastAPI authentication and OTP verification endpoints. */
const OTP_KEY = 'rh_pending_verification';
const RESEND_SECS = 30;
const $ = id => document.getElementById(id);
const isEmail = value => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value);
const setMsg = (element, text, type = '') => {
    element.classList.remove('error', 'success');
    if (type) element.classList.add(type);
    element.textContent = text;
};
const card = $('auth-card');
let resendTimer = null;

const roleOf = name => document.querySelector(`input[name="${name}"]:checked`).value === 'owner' ? 'admin' : 'player';
const goDashboard = user => location.replace(user.role === 'admin' ? 'owner.html' : 'home.html');
function updateLoginCopy() {
    const isOwner = roleOf('login-role') === 'admin';
    $('login-title').textContent = isOwner ? 'WELCOME BACK, OWNER!' : 'WELCOME BACK, GAMER!';
    $('login-subtitle').textContent = isOwner
        ? 'Sign in to manage your arena.'
        : 'Sign in to find arenas and manage your sessions.';
}
document.querySelectorAll('input[name="login-role"]').forEach(input => {
    input.addEventListener('change', updateLoginCopy);
});
updateLoginCopy();

const getPending = () => {
    try { return JSON.parse(sessionStorage.getItem(OTP_KEY)); } catch (_) { return null; }
};
const setPending = value => sessionStorage.setItem(OTP_KEY, JSON.stringify(value));

function startCooldown(seconds = RESEND_SECS) {
    const button = $('resend-btn');
    let remaining = seconds;
    clearInterval(resendTimer);
    const paint = () => {
        button.disabled = remaining > 0;
        button.textContent = remaining > 0 ? `Resend code (${remaining}s)` : 'Resend code';
    };
    paint();
    resendTimer = setInterval(() => {
        remaining -= 1;
        paint();
        if (remaining <= 0) clearInterval(resendTimer);
    }, 1000);
}

function showVerify(challenge) {
    card.classList.add('verifying');
    $('verify-subtitle').textContent = challenge.isSignup
        ? challenge.whatsappSent
            ? `Enter the 6-digit code sent to ${challenge.email} by email and WhatsApp.`
            : `Enter the 6-digit code sent to ${challenge.email} by email. WhatsApp delivery is unavailable.`
        : `Enter the 6-digit code sent to ${challenge.email}.`;
    $('verify-input').value = '';
    setMsg($('verify-message'), '');
    startCooldown();
    $('verify-input').focus();
}

function showAuth() {
    sessionStorage.removeItem(OTP_KEY);
    clearInterval(resendTimer);
    card.classList.remove('verifying');
}

document.querySelector('.forgot-link').addEventListener('click', event => {
    event.preventDefault();
    setMsg($('login-message'), 'Password reset is coming in a later phase. Please contact the arena.');
});

$('login-form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.target;
    const message = $('login-message');
    const email = form.email.value.trim();
    const password = form.password.value;
    if (!isEmail(email) || !password) return setMsg(message, 'Enter a valid email and password.', 'error');

    const button = form.querySelector('button');
    button.disabled = true;
    setMsg(message, 'Checking...');
    try {
        const loginResult = await RH.startLogin(
            email,
            password,
            roleOf('login-role'),
            form.remember.checked
        );
        if (loginResult.user) return goDashboard(loginResult.user);
        const challenge = loginResult;
        const pending = { challengeId: challenge.challenge_id, email: challenge.email, isSignup: false };
        setPending(pending);
        form.password.value = '';
        setMsg(message, '');
        showVerify(pending);
    } catch (error) {
        setMsg(message, error.message, 'error');
        form.password.value = '';
    } finally {
        button.disabled = false;
    }
});

$('register-form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.target;
    const message = $('register-message');
    const name = form.fullname.value.trim();
    const email = form.email.value.trim();
    const password = form.password.value;
    if (name.length < 2) return setMsg(message, 'Enter your full name.', 'error');
    if (!isEmail(email)) return setMsg(message, 'Enter a valid email address.', 'error');
    if (password !== form['confirm-password'].value) return setMsg(message, 'Passwords do not match.', 'error');
    const role = roleOf('register-role');

    const button = form.querySelector('button');
    button.disabled = true;
    setMsg(message, 'Sending code...');
    try {
        const registration = {
            name,
            email,
            phone: form.phone.value.trim(),
            password
        };
        if (role === 'player') registration.area = $('reg-area').value;
        const challenge = await RH.startRegistration(registration, role);
        const pending = {
            challengeId: challenge.challenge_id,
            email: challenge.email,
            isSignup: true,
            whatsappSent: challenge.whatsapp_sent
        };
        setPending(pending);
        form.password.value = '';
        form['confirm-password'].value = '';
        setMsg(message, '');
        showVerify(pending);
    } catch (error) {
        setMsg(message, error.message, 'error');
    } finally {
        button.disabled = false;
    }
});

$('verify-form').addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.target.querySelector('button[type="submit"]');
    const message = $('verify-message');
    const code = $('verify-input').value.trim();
    const pending = getPending();
    if (!/^\d{6}$/.test(code)) return setMsg(message, 'Enter the 6-digit verification code you received.', 'error');
    if (!pending) return setMsg(message, 'Your verification session expired. Please start again.', 'error');

    button.disabled = true;
    try {
        const user = await RH.verifyCode(pending.challengeId, code);
        sessionStorage.removeItem(OTP_KEY);
        goDashboard(user);
    } catch (error) {
        setMsg(message, error.message, 'error');
    } finally {
        button.disabled = false;
    }
});

$('resend-btn').addEventListener('click', async () => {
    const pending = getPending();
    if (!pending) {
        showAuth();
        setMsg($('login-message'), 'Your verification session expired. Please start again.', 'error');
        return;
    }
    const button = $('resend-btn');
    const message = $('verify-message');
    button.disabled = true;
    try {
        const result = await RH.resendCode(pending.challengeId);
        pending.email = result.email;
        if (pending.isSignup) pending.whatsappSent = result.whatsapp_sent;
        setPending(pending);
        setMsg(
            message,
            pending.isSignup && !pending.whatsappSent
                ? 'A new code was sent by email; WhatsApp delivery is unavailable.'
                : 'A new code was sent.',
            'success'
        );
        startCooldown();
    } catch (error) {
        setMsg(message, error.message, 'error');
        if (error.message.startsWith('Please wait ')) {
            const seconds = Number.parseInt(error.message.match(/\d+/)?.[0] || '1', 10);
            startCooldown(seconds);
        } else {
            button.disabled = false;
        }
    }
});

$('verify-back').addEventListener('click', showAuth);
$('reg-area').innerHTML = RH.areas.map(area => `<option>${RH.esc(area)}</option>`).join('');
function updateRegistrationFields() {
    const isOwner = roleOf('register-role') === 'admin';
    $('reg-area-group').hidden = isOwner;
    $('reg-area').required = !isOwner;
}
document.querySelectorAll('input[name="register-role"]').forEach(input => {
    input.addEventListener('change', updateRegistrationFields);
});
updateRegistrationFields();

(async function restore() {
    try {
        const user = await RH.session();
        if (user) return goDashboard(user);
        const pending = getPending();
        if (pending) showVerify(pending);
    } catch (error) {
        setMsg($('login-message'), `Unable to connect to the API: ${error.message}`, 'error');
    }
})();
