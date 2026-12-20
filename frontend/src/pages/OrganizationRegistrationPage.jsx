import React, { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';

import {
  isOrganizationRegistrationEnabled,
  registerOrganization,
} from '../services/organizationService';
import { resendVerification } from '../services/authService';

const INITIAL_FORM = {
  organization_name: '',
  organization_slug: '',
  admin_full_name: '',
  admin_email: '',
  password: '',
  confirm_password: '',
};

function slugify(value) {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 63);
}

function passwordChecks(password) {
  return [
    ['At least 8 characters', password.length >= 8],
    ['Uppercase and lowercase letters', /[A-Z]/.test(password) && /[a-z]/.test(password)],
    ['A number and special character', /\d/.test(password) && /[^A-Za-z0-9]/.test(password)],
  ];
}

function validate(form) {
  const errors = {};
  if (form.organization_name.trim().length < 2) errors.organization_name = 'Enter an organization name.';
  if (!/^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/.test(form.organization_slug) || form.organization_slug.length > 63) {
    errors.organization_slug = 'Use lowercase letters, numbers, and hyphens.';
  }
  if (!form.admin_full_name.trim()) errors.admin_full_name = 'Enter the administrator name.';
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.admin_email)) errors.admin_email = 'Enter a valid email address.';
  if (!passwordChecks(form.password).every(([, valid]) => valid)) errors.password = 'Meet all password requirements.';
  if (form.password !== form.confirm_password) errors.confirm_password = 'Passwords do not match.';
  return errors;
}

function backendMessage(error) {
  if (error?.status === 0) return 'Cannot reach the server. Check that the API is running and try again.';
  if (error?.status === 404) return 'Organization registration is not currently available.';
  if (error?.status === 409) return 'That organization slug or administrator email is already in use.';
  if (error?.status === 422) return error.message || 'Check the highlighted registration fields.';
  return 'Registration could not be completed. Please try again.';
}

export default function OrganizationRegistrationPage() {
  const enabled = isOrganizationRegistrationEnabled();
  const [form, setForm] = useState(INITIAL_FORM);
  const [slugEdited, setSlugEdited] = useState(false);
  const [errors, setErrors] = useState({});
  const [serverError, setServerError] = useState('');
  const [success, setSuccess] = useState(null);
  const [loading, setLoading] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmation, setShowConfirmation] = useState(false);
  const [resendLoading, setResendLoading] = useState(false);
  const [resendCooldown, setResendCooldown] = useState(0);
  const [resendMessage, setResendMessage] = useState('');

  useEffect(() => {
    if (resendCooldown <= 0) return undefined;
    const timer = window.setTimeout(() => setResendCooldown((value) => value - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [resendCooldown]);

  const checks = useMemo(() => passwordChecks(form.password), [form.password]);

  const update = (field, value) => {
    setForm((current) => ({ ...current, [field]: value }));
    setErrors((current) => ({ ...current, [field]: undefined }));
    setServerError('');
  };

  const handleResend = async () => {
    const email = success?.administrator?.email;
    if (!email || resendLoading || resendCooldown > 0) return;
    setResendLoading(true);
    setResendMessage('');
    try {
      const result = await resendVerification(email);
      setResendMessage('If verification is required, instructions will be sent.');
      const cooldown = Number(result?.data?.cooldown_seconds ?? 300);
      setResendCooldown(cooldown);
    } catch {
      setResendMessage('We could not request verification instructions. Please try again later.');
    } finally {
      setResendLoading(false);
    }
  };

  const handleOrganizationName = (value) => {
    setForm((current) => ({
      ...current,
      organization_name: value,
      organization_slug: slugEdited ? current.organization_slug : slugify(value),
    }));
    setErrors((current) => ({ ...current, organization_name: undefined, organization_slug: undefined }));
    setServerError('');
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    const validationErrors = validate(form);
    setErrors(validationErrors);
    setServerError('');
    if (Object.keys(validationErrors).length || loading) return;

    setLoading(true);
    try {
      const result = await registerOrganization({ ...form });
      setForm(INITIAL_FORM);
      const registration = result?.data || result;
      setResendCooldown(registration.verification_resend_cooldown_seconds ?? 0);
      setSuccess(registration);
    } catch (error) {
      setServerError(backendMessage(error));
    } finally {
      setLoading(false);
    }
  };

  if (!enabled) {
    return (
      <div className="auth-page auth-page-single">
        <div className="auth-right auth-right-full">
          <div className="auth-panel">
            <div className="auth-panel-header">
              <h1 className="auth-panel-title">Registration unavailable.</h1>
              <p className="auth-panel-subtitle">Organization onboarding is not enabled for this deployment.</p>
            </div>
            <Link className="auth-submit auth-link-button" to="/login">Return to sign in →</Link>
          </div>
        </div>
      </div>
    );
  }

  if (success) {
    if (success.verification_required) {
      return (
        <div className="auth-page auth-page-single">
          <div className="auth-right auth-right-full">
            <motion.div className="auth-panel" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}>
              <div className="auth-panel-header">
                <h1 className="auth-panel-title">{success.verification_email_status === 'failed' ? 'Workspace created.' : 'Check your email.'}</h1>
                <p className="auth-panel-subtitle">
                  {success.verification_email_status === 'failed'
                    ? 'We couldn’t send the verification email. Retry below when resend is available; you don’t need to register again.'
                    : success.verification_email_status === 'accepted'
                      ? `The email service accepted verification instructions for ${success.administrator?.email}. Check your inbox and spam folder.`
                      : `Verification instructions were requested for ${success.administrator?.email}.`}
                </p>
              </div>
              <p className="auth-verification-copy">
                Verify the administrator email address before signing in to {success.organization?.name}.
              </p>
              {resendMessage && <p className="auth-inline-message" role="status">{resendMessage}</p>}
              <button
                type="button"
                className="auth-secondary-button"
                onClick={handleResend}
                disabled={resendLoading || resendCooldown > 0}
              >
                {resendLoading
                  ? 'Sending…'
                  : resendCooldown > 0
                    ? `Resend available in ${resendCooldown}s`
                    : 'Resend verification email'}
              </button>
              <Link className="auth-submit auth-link-button" to="/login">Back to login →</Link>
            </motion.div>
          </div>
        </div>
      );
    }
    return (
      <div className="auth-page auth-page-single">
        <div className="auth-right auth-right-full">
          <motion.div className="auth-panel" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}>
            <div className="auth-panel-header">
              <h1 className="auth-panel-title">Workspace created.</h1>
              <p className="auth-panel-subtitle">
                {success.organization?.name} and its administrator account are ready. Email ownership has not been verified.
              </p>
            </div>
            <Link className="auth-submit auth-link-button" to="/login">Continue to sign in →</Link>
          </motion.div>
        </div>
      </div>
    );
  }

  const field = (id, label, type = 'text', autoComplete = 'off') => (
    <div className="auth-field">
      <label className="auth-field-label" htmlFor={`register-${id}`}>{label}</label>
      <input
        id={`register-${id}`}
        type={type}
        className={`auth-input${errors[id] ? ' auth-input-invalid' : ''}`}
        value={form[id]}
        onChange={(event) => {
          if (id === 'organization_slug') setSlugEdited(true);
          update(id, event.target.value);
        }}
        autoComplete={autoComplete}
        aria-invalid={Boolean(errors[id])}
        aria-describedby={errors[id] ? `register-${id}-error` : undefined}
      />
      {errors[id] && <p className="auth-inline-error" id={`register-${id}-error`}>{errors[id]}</p>}
    </div>
  );

  return (
    <div className="auth-page auth-page-single">
      <div className="auth-right auth-right-full">
        <motion.div className="auth-panel auth-registration-panel" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}>
          <div className="auth-panel-header">
            <div className="auth-label">AXON onboarding</div>
            <h1 className="auth-panel-title">Create your workspace.</h1>
            <p className="auth-panel-subtitle">Start with an isolated organization and administrator account.</p>
          </div>

          <form className="auth-form registration-form" onSubmit={handleSubmit} noValidate>
            <h2 className="registration-section-title">Organization details</h2>
            <div className="auth-field">
              <label className="auth-field-label" htmlFor="register-organization_name">Organization name</label>
              <input id="register-organization_name" className="auth-input" value={form.organization_name} onChange={(event) => handleOrganizationName(event.target.value)} autoComplete="organization" />
              {errors.organization_name && <p className="auth-inline-error">{errors.organization_name}</p>}
            </div>
            {field('organization_slug', 'Organization slug')}

            <h2 className="registration-section-title">Administrator details</h2>
            {field('admin_full_name', 'Full name', 'text', 'name')}
            {field('admin_email', 'Email address', 'email', 'email')}
            <div className="auth-field">
              <label className="auth-field-label" htmlFor="register-password">Password</label>
              <div className="auth-password-wrap">
                <input id="register-password" type={showPassword ? 'text' : 'password'} className="auth-input" value={form.password} onChange={(event) => update('password', event.target.value)} autoComplete="new-password" aria-describedby="password-requirements" />
                <button type="button" className="auth-password-toggle" onClick={() => setShowPassword((value) => !value)}>{showPassword ? 'Hide' : 'Show'}</button>
              </div>
              <ul className="password-requirements" id="password-requirements">
                {checks.map(([label, valid]) => <li className={valid ? 'valid' : ''} key={label}>{valid ? '✓' : '○'} {label}</li>)}
              </ul>
              {errors.password && <p className="auth-inline-error">{errors.password}</p>}
            </div>
            <div className="auth-field">
              <label className="auth-field-label" htmlFor="register-confirm_password">Confirm password</label>
              <div className="auth-password-wrap">
                <input id="register-confirm_password" type={showConfirmation ? 'text' : 'password'} className="auth-input" value={form.confirm_password} onChange={(event) => update('confirm_password', event.target.value)} autoComplete="new-password" aria-invalid={Boolean(errors.confirm_password)} />
                <button type="button" className="auth-password-toggle" onClick={() => setShowConfirmation((value) => !value)}>{showConfirmation ? 'Hide' : 'Show'}</button>
              </div>
              {errors.confirm_password && <p className="auth-inline-error">{errors.confirm_password}</p>}
            </div>

            {serverError && <motion.p className="auth-error" role="alert" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>{serverError}</motion.p>}
            <button type="submit" className="auth-submit" disabled={loading}>{loading ? <span className="auth-loading-dots"><span /><span /><span /></span> : 'Create workspace →'}</button>
          </form>
          <p className="auth-switch">Already have an account? <Link to="/login">Sign in</Link></p>
        </motion.div>
      </div>
    </div>
  );
}
