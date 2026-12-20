import React, { useRef, useState } from 'react';
import { authService } from '../services/authService';
import { clearAccessToken } from '../services/api';

const FIELDS = [
  ['current', 'Current password', 'current-password'],
  ['replacement', 'New password', 'new-password'],
  ['confirmation', 'Confirm new password', 'new-password'],
];
const EMPTY = { current: '', replacement: '', confirmation: '' };

export default function ChangePasswordSection() {
  const [passwords, setPasswords] = useState(EMPTY);
  const [visible, setVisible] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const submitting = useRef(false);
  const { current, replacement, confirmation } = passwords;
  const rules = [
    ['At least 8 characters', replacement.length >= 8],
    ['Uppercase and lowercase letters', /[A-Z]/.test(replacement) && /[a-z]/.test(replacement)],
    ['A number and special character', /\d/.test(replacement) && /[^A-Za-z0-9]/.test(replacement)],
  ];

  const submit = async (event) => {
    event.preventDefault();
    if (submitting.current) return;
    if (!rules.every(([, valid]) => valid)) return setError('Meet all the password requirements.');
    if (replacement !== confirmation) return setError('New passwords do not match.');
    if (replacement === current) return setError('Choose a different password.');
    submitting.current = true;
    setLoading(true);
    setError('');
    try {
      await authService.changePassword(current, replacement, confirmation);
      setPasswords(EMPTY);
      clearAccessToken();
      window.location.replace('/login?passwordChanged=1');
    } catch (failure) {
      setPasswords((values) => ({ ...values, current: '' }));
      setError({
        400: 'Check your current password and try again.',
        409: 'Your account security changed. Sign in again before retrying.',
        429: 'Too many attempts. Try again later.',
      }[failure?.status] || 'Unable to change your password. Try again.');
    } finally {
      submitting.current = false;
      setLoading(false);
    }
  };

  return (
    <section className="email-security" aria-labelledby="change-password-heading">
      <h3 id="change-password-heading">Change Password</h3>
      <form className="profile-form" onSubmit={submit}>
        {FIELDS.map(([key, label, autoComplete]) => (
          <React.Fragment key={key}>
            <label htmlFor={`password-change-${key}`}>{label}</label>
            <div className="password-field">
              <input id={`password-change-${key}`} className="axon-input"
                type={visible[key] ? 'text' : 'password'} autoComplete={autoComplete}
                maxLength={128} required disabled={loading} value={passwords[key]}
                onChange={(event) => setPasswords({ ...passwords, [key]: event.target.value })}
                aria-describedby={key === 'replacement' ? 'password-change-requirements' : undefined}
              />
              <button type="button" className="password-toggle"
                aria-label={`${visible[key] ? 'Hide' : 'Show'} ${label.toLowerCase()}`}
                onClick={() => setVisible({ ...visible, [key]: !visible[key] })}>
                {visible[key] ? 'Hide' : 'Show'}
              </button>
            </div>
          </React.Fragment>
        ))}
        <ul id="password-change-requirements" className="password-requirements">
          {rules.map(([label, valid]) => <li key={label}>{valid ? '✓' : '○'} {label}</li>)}
        </ul>
        {error && <p role="alert" className="auth-error">{error}</p>}
        <button type="submit" className="axon-button axon-button--primary" disabled={loading}>
          {loading ? 'Updating…' : 'Change Password'}
        </button>
      </form>
    </section>
  );
}
