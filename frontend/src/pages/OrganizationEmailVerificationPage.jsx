import React, { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { motion } from 'framer-motion';

import { verifyEmail } from '../services/authService';

function verificationError(error) {
  if (error?.status === 0) return 'Cannot reach the server. Please try again later.';
  if (error?.status === 400) return 'This verification link is invalid, expired, or already used.';
  return 'We could not verify this email address. Please request a new link.';
}

export default function OrganizationEmailVerificationPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [token] = useState(() => searchParams.get('token') || '');
  const [state, setState] = useState(token ? 'ready' : 'missing');
  const [error, setError] = useState('');

  const handleVerify = async () => {
    if (!token || state === 'submitting' || state === 'success') return;
    setState('submitting');
    setError('');
    try {
      await verifyEmail(token);
      setState('success');
      // Remove the one-time token from the address bar after a successful use.
      navigate('/verify-email', { replace: true });
    } catch (requestError) {
      setState('error');
      setError(verificationError(requestError));
    }
  };

  return (
    <div className="auth-page auth-page-single">
      <div className="auth-right auth-right-full">
        <motion.div className="auth-panel" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}>
          <div className="auth-panel-header">
            <div className="auth-label">AXON email verification</div>
            <h1 className="auth-panel-title">
              {state === 'success' ? 'Email verified.' : 'Verify your email.'}
            </h1>
            <p className="auth-panel-subtitle">
              {state === 'success'
                ? 'Your administrator account can now sign in.'
                : 'Confirm your administrator email address to continue.'}
            </p>
          </div>

          {state === 'missing' && (
            <p className="auth-error" role="alert">
              This page needs a verification link. Request a new email from the sign-in page.
            </p>
          )}
          {state === 'error' && <p className="auth-error" role="alert">{error}</p>}
          {state === 'success' && <p className="auth-inline-message" role="status">Verification completed successfully.</p>}

          {state === 'ready' && (
            <button type="button" className="auth-submit" onClick={handleVerify}>
              Verify email →
            </button>
          )}
          {state === 'submitting' && (
            <button type="button" className="auth-submit" disabled>
              Verifying…
            </button>
          )}
          {(state === 'success' || state === 'missing' || state === 'error') && (
            <Link className="auth-submit auth-link-button" to="/login">Continue to login →</Link>
          )}
        </motion.div>
      </div>
    </div>
  );
}
