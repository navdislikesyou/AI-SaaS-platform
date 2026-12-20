import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { motion } from 'framer-motion';

import { authService } from '../services/authService';
import { clearAccessToken, getAccessToken } from '../services/api';

export default function AccountEmailConfirmationPage({ current = false }) {
  const [params] = useSearchParams();
  const [token] = useState(() => params.get('token') || '');
  const [status, setStatus] = useState(token ? 'ready' : 'missing');
  const [message, setMessage] = useState('');
  const [password, setPassword] = useState('');
  const [needsPassword, setNeedsPassword] = useState(false);
  const [signedIn] = useState(() => Boolean(getAccessToken()));

  useEffect(() => {
    if (token) window.history.replaceState({}, document.title, window.location.pathname);
  }, [token]);

  const verify = async (event) => {
    event?.preventDefault();
    if (!token || status === 'loading' || status === 'success' || status === 'pending') return;
    if (needsPassword && !password) return;
    setStatus('loading');
    setMessage('');
    try {
      const result = current
        ? await authService.confirmCurrentEmail(token)
        : await authService.confirmEmailChange(token, needsPassword ? password : undefined);
      setPassword('');
      setNeedsPassword(false);
      if (!current && result?.data?.confirmed) clearAccessToken();
      // Tell other tabs to recheck their authenticated state; never share tokens.
      try { localStorage.setItem('axon:account-confirmation', crypto.randomUUID()); } catch { /* Focus refresh is the fallback. */ }
      setStatus(!current && result?.data?.confirmed === false ? 'pending' : 'success');
      setMessage(result?.message || 'Confirmation accepted.');
    } catch (error) {
      if (!current && error?.status === 401) {
        setNeedsPassword(true);
        setStatus('ready');
        setMessage('Re-enter your current password to authorize this email change.');
      } else {
        setStatus('error');
        setMessage(error?.status === 0
          ? 'Cannot reach the server. Please try again later.'
          : 'This confirmation link is invalid, expired, or already used.');
      }
    }
  };

  const destination = current && signedIn ? '/settings' : '/login';
  const destinationLabel = destination === '/settings' ? 'Continue to Settings' : 'Continue to Login';

  return (
    <div className="auth-page auth-page-single account-confirmation-page">
      <div className="auth-right auth-right-full">
        <motion.main className="auth-panel confirmation-panel" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}>
          <div className="auth-panel-logo">AXON<span className="auth-panel-logo-dot">.</span></div>
          <div className="auth-panel-header">
            <div className="auth-label">AXON account security</div>
            <h1 className="auth-panel-title">{status === 'success' ? 'Confirmation complete.' : current ? 'Verify current email.' : 'Confirm email change.'}</h1>
            <p className="auth-panel-subtitle">{current ? 'Confirm that you own your current email address.' : 'Secure your new address before it replaces your current one.'}</p>
          </div>
          {status === 'missing' && <p className="auth-error" role="alert">This page needs a confirmation link. Request a new email from Settings.</p>}
          {status === 'error' && <p className="auth-error" role="alert">{message}</p>}
          {status === 'success' && <p className="auth-inline-message confirmation-state" role="status">{message}</p>}
          {status === 'pending' && (
            <div className="confirmation-state confirmation-state--pending" role="status">
              <strong>One of two email confirmations complete</strong>
              <p>{message} Open the link sent to your other email address to finish the change.</p>
              <div className="confirmation-progress" aria-label="Email confirmation progress">
                <span className="confirmation-progress-step confirmation-progress-step--done">1. This address confirmed</span>
                <span className="confirmation-progress-step">2. Other address pending</span>
              </div>
            </div>
          )}
          {(status === 'ready' || status === 'loading') && (
            <form className="auth-form" onSubmit={verify}>
              {needsPassword && (
                <div className="auth-field">
                  <label className="auth-field-label" htmlFor="confirmation-password">Current password</label>
                  <input id="confirmation-password" className="auth-input" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required />
                  <p className="confirmation-copy" role="status">{message}</p>
                </div>
              )}
              <button type="submit" className="auth-submit confirmation-submit" disabled={status === 'loading' || (needsPassword && !password)}>
                {status === 'loading' ? 'Confirming…' : needsPassword ? 'Confirm with password' : 'Confirm securely'}
              </button>
            </form>
          )}
          {status === 'success' && (
            current && signedIn
              ? <Link className="auth-submit auth-link-button confirmation-submit" to={destination}>{destinationLabel} →</Link>
              : <a className="auth-submit auth-link-button confirmation-submit" href={destination}>{destinationLabel} →</a>
          )}
          {(status === 'pending' || status === 'missing' || status === 'error') && (
            <a className="auth-secondary-button auth-link-button confirmation-secondary" href={destination}>{destinationLabel}</a>
          )}
        </motion.main>
      </div>
    </div>
  );
}
