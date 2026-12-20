import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';

import RecoveryLayout from './RecoveryLayout';
import { resetPassword } from '../services/authService';

const PASSWORD_RULES = [
  ['At least 8 characters', (value) => value.length >= 8],
  ['Uppercase and lowercase letters', (value) => /[A-Z]/.test(value) && /[a-z]/.test(value)],
  ['A number and special character', (value) => /\d/.test(value) && /[^A-Za-z0-9]/.test(value)],
];

/** Redeem a URL token held only in memory, then return to sign-in. */
export default function ResetPasswordPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [token] = useState(() => {
    return new URLSearchParams(location.search).get('token') || '';
  });
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmation, setShowConfirmation] = useState(false);
  const [status, setStatus] = useState(token ? 'ready' : 'missing');
  const [error, setError] = useState('');

  // Keep the router's location in sync, including MemoryRouter in tests.
  useEffect(() => {
    if (!location.search) return;
    // Capture the token during render, then clean the URL after commit. Doing this
    // in the state initializer loses it under Strict Mode's double initialization.
    if (typeof window !== 'undefined' && window.location.pathname === location.pathname) {
      window.history.replaceState(window.history.state, '', `${location.pathname}${location.hash}`);
    }
    navigate(`${location.pathname}${location.hash}`, { replace: true });
  }, [location.hash, location.pathname, location.search, navigate]);

  const submit = async (event) => {
    event.preventDefault();
    if (!token || status !== 'ready') return;
    if (!PASSWORD_RULES.every(([, check]) => check(password))) {
      setError('Use at least 8 characters with uppercase and lowercase letters, a number, and a symbol.');
      return;
    }
    if (password !== confirmation) {
      setError('Passwords do not match.');
      return;
    }
    setStatus('submitting');
    setError('');
    try {
      await resetPassword(token, password, confirmation);
      setPassword('');
      setConfirmation('');
      setStatus('success');
    } catch (requestError) {
      if (requestError?.status === 400 || requestError?.status === 404) {
        setStatus('invalid');
        setPassword('');
        setConfirmation('');
      } else {
        setStatus('ready');
        setError('We could not update your password. Please try again.');
      }
    }
  };

  return (
    <RecoveryLayout
      eyebrow="02 / SECURE YOUR ACCOUNT"
      title={status === 'success' ? 'Password updated.' : 'Set a new password.'}
      description={status === 'success'
        ? 'Your new password is ready. Sign in when you are ready.'
        : 'Choose a strong password to regain access to your workspace.'}
    >
      {status === 'missing' && (
        <div className="recovery-result" role="alert">
          <p>This page needs a reset link. Request a new one to continue.</p>
          <Link className="auth-submit auth-link-button" to="/forgot-password">Request a reset link</Link>
        </div>
      )}
      {status === 'success' && (
        <div className="recovery-result" role="status">
          <span className="recovery-result-icon" aria-hidden="true">OK</span>
          <p>Your password has been changed.</p>
          <Link className="auth-submit auth-link-button" to="/login">Continue to sign in</Link>
        </div>
      )}
      {status === 'invalid' && (
        <div className="recovery-result" role="alert">
          <p>This reset link is invalid, expired, or already used. Request a new link.</p>
          <Link className="auth-submit auth-link-button" to="/forgot-password">Request a reset link</Link>
        </div>
      )}
      {(status === 'ready' || status === 'submitting') && (
        <form className="auth-form" onSubmit={submit} noValidate>
          <div className="auth-field">
            <label className="auth-field-label" htmlFor="reset-password">New password</label>
            <input id="reset-password" className="auth-input" type={showPassword ? 'text' : 'password'} autoComplete="new-password"
              value={password} onChange={(event) => setPassword(event.target.value)} required minLength={8} maxLength={128} />
            <button className="recovery-visibility" type="button" onClick={() => setShowPassword((shown) => !shown)}
              aria-label={showPassword ? 'Hide new password' : 'Show new password'}>
              {showPassword ? 'Hide password' : 'Show password'}
            </button>
          </div>
          <ul className="password-requirements" aria-label="Password requirements">
            {PASSWORD_RULES.map(([label, check]) => (
              <li key={label} className={check(password) ? 'valid' : ''}>{label}</li>
            ))}
          </ul>
          <div className="auth-field">
            <label className="auth-field-label" htmlFor="reset-confirmation">Confirm new password</label>
            <input id="reset-confirmation" className="auth-input" type={showConfirmation ? 'text' : 'password'} autoComplete="new-password"
              value={confirmation} onChange={(event) => setConfirmation(event.target.value)} required maxLength={128} />
            <button className="recovery-visibility" type="button" onClick={() => setShowConfirmation((shown) => !shown)}
              aria-label={showConfirmation ? 'Hide confirm password' : 'Show confirm password'}>
              {showConfirmation ? 'Hide password' : 'Show password'}
            </button>
          </div>
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button className="auth-submit recovery-submit" type="submit" disabled={status === 'submitting'}>
            {status === 'submitting' ? 'Updating...' : 'Update password'}
          </button>
        </form>
      )}
    </RecoveryLayout>
  );
}
