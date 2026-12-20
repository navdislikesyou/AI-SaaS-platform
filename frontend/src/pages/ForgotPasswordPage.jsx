import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import RecoveryLayout from './RecoveryLayout';
import { forgotPassword } from '../services/authService';

const SENT_MESSAGE = 'If this address is eligible, password reset instructions are on their way.';

/** Request a reset link without disclosing whether the address has an account. */
export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState('');
  const [cooldown, setCooldown] = useState(0);

  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const timer = window.setTimeout(() => setCooldown((remaining) => remaining - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  const submit = async (event) => {
    event.preventDefault();
    if (status === 'submitting' || (status === 'sent' && cooldown > 0)) return;
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
      setError('Enter a valid work email address.');
      return;
    }
    setStatus('submitting');
    setError('');
    try {
      const result = await forgotPassword(email);
      setCooldown(Math.max(0, Number(result?.data?.cooldown_seconds) || 0));
      setStatus('sent');
    } catch (requestError) {
      setStatus('idle');
      setError(requestError?.status === 0
        ? 'Cannot reach the server. Please try again later.'
        : 'We could not request a reset link. Please try again later.');
    }
  };

  return (
    <RecoveryLayout
      eyebrow="01 / RECOVER ACCESS"
      title={status === 'sent' ? 'Check your inbox.' : 'Forgot your password?'}
      description={status === 'sent'
        ? 'We have processed your request.'
        : 'Enter your work email and we will send a secure reset link if the account is eligible.'}
    >
      {status === 'sent' ? (
        <div className="recovery-result" role="status">
          <span className="recovery-result-icon" aria-hidden="true">OK</span>
          <p>{SENT_MESSAGE}</p>
          {cooldown > 0 && <p className="recovery-cooldown">You can request another link in {cooldown} seconds.</p>}
          {cooldown === 0 && (
            <button className="recovery-resend" type="button" onClick={submit}>Send another link</button>
          )}
          <Link className="auth-submit auth-link-button" to="/login">Return to sign in</Link>
        </div>
      ) : (
        <form className="auth-form" onSubmit={submit} noValidate>
          <div className="auth-field">
            <label className="auth-field-label" htmlFor="recovery-email">Work email address</label>
            <input
              id="recovery-email"
              className="auth-input"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="email"
              placeholder="you@company.com"
              required
            />
          </div>
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button className="auth-submit recovery-submit" type="submit" disabled={status === 'submitting'}>
            {status === 'submitting' ? 'Requesting...' : 'Send reset link'}
          </button>
        </form>
      )}
    </RecoveryLayout>
  );
}
