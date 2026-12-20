import React from 'react';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import SettingsPage from './SettingsPage';

const service = vi.hoisted(() => ({
  profile: vi.fn(), update: vi.fn(), verify: vi.fn(), change: vi.fn(), cancel: vi.fn(),
  sync: vi.fn(), password: vi.fn(),
}));

vi.mock('../components/Navigation', () => ({ default: () => <nav>Navigation</nav> }));
vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ syncAccountProfile: service.sync, user: { id: 'secret-user-id', email: 'old@example.test', name: 'Ada User', fullName: 'Ada User', organizationName: 'Acme', role: 'admin', emailVerifiedAt: null } }),
}));
vi.mock('../context/authRoles', () => ({ ROLES: { ADMIN: 'admin' } }));
vi.mock('../services/authService', () => ({
  authService: {
    getAccountProfile: (...args) => service.profile(...args),
    updateAccountProfile: (...args) => service.update(...args),
    requestCurrentEmailVerification: (...args) => service.verify(...args),
    requestEmailChange: (...args) => service.change(...args),
    cancelEmailChange: (...args) => service.cancel(...args),
    changePassword: (...args) => service.password(...args),
  },
}));
vi.mock('framer-motion', () => ({
  motion: { div: ({ children, ...props }) => <div {...props}>{children}</div> },
  AnimatePresence: ({ children }) => children,
}));

describe('SettingsPage email security', () => {
  it('reloads the profile after another tab confirms an email', async () => {
    render(<SettingsPage />);
    await screen.findByText('Not verified');
    const updated = { email: 'new@example.test', email_verified_at: '2026-01-01T00:00:00Z' };
    service.profile.mockResolvedValue({ data: updated });
    await act(async () => {
      window.dispatchEvent(new StorageEvent('storage', { key: 'axon:account-confirmation' }));
    });
    expect(await screen.findByText('Verified')).toBeInTheDocument();
    expect(screen.getAllByText('new@example.test').length).toBeGreaterThan(0);
    expect(service.sync).toHaveBeenLastCalledWith(updated);
  });

  it('validates password confirmation and reports rejected reauthentication', async () => {
    const user = userEvent.setup();
    service.password.mockRejectedValue({ status: 400 });
    render(<SettingsPage />);
    const current = screen.getByLabelText('Current password', { selector: '#password-change-current' });
    const confirmation = screen.getByLabelText('Confirm new password');
    await user.type(current, 'WrongCurrent1!');
    await user.type(screen.getByLabelText('New password', { exact: true }), 'Replacement2!');
    await user.type(confirmation, 'Mismatch3!');
    const submit = screen.getByRole('button', { name: 'Change Password' });
    await user.click(submit);
    expect(screen.getByRole('alert')).toHaveTextContent(/do not match/i);
    expect(service.password).not.toHaveBeenCalled();
    await user.clear(confirmation);
    await user.type(confirmation, 'Replacement2!');
    await user.click(submit);
    expect(service.password).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole('alert')).toHaveTextContent(/check your current password/i);
    expect(current).toHaveValue('');
  });
  beforeEach(() => {
    vi.clearAllMocks();
    service.profile.mockResolvedValue({ data: { email: 'old@example.test', organization_name: 'Acme', email_verified_at: null } });
    service.change.mockResolvedValue({ data: { pending: true, requested_email: 'new@example.test' } });
    service.update.mockResolvedValue({});
    service.verify.mockResolvedValue({});
    service.cancel.mockResolvedValue({});
  });

  it('requests current-email verification with the password and clears it', async () => {
    const user = userEvent.setup(); render(<SettingsPage />);
    const verify = await screen.findByRole('button', { name: 'Verify Email' });
    expect(verify).toBeDisabled();
    expect(verify).toHaveClass('axon-button--primary');
    await user.type(screen.getByLabelText('Current password', { selector: '#current-email-password' }), 'Password123!');
    expect(verify).toBeEnabled();
    await user.click(verify);
    expect(service.verify).toHaveBeenCalledWith('Password123!');
    expect(await screen.findByText(/instructions were requested/i)).toBeInTheDocument();
    expect(screen.getByLabelText('Current password', { selector: '#current-email-password' })).toHaveValue('');
  });

  it('starts a legacy email change with reauthentication and supports cancellation', async () => {
    const user = userEvent.setup(); render(<SettingsPage />);
    const request = screen.getByRole('button', { name: 'Request Email Change' });
    expect(request).toBeDisabled();
    expect(request).toHaveClass('axon-button--primary');
    await user.type(screen.getByLabelText('New email'), 'not-an-email');
    await user.type(screen.getByLabelText('Current password', { selector: '#change-email-password' }), 'Password123!');
    expect(request).toBeDisabled();
    await user.clear(screen.getByLabelText('New email'));
    await user.type(screen.getByLabelText('New email'), 'new@example.test');
    expect(request).toBeEnabled();
    await user.click(request);
    expect(service.change).toHaveBeenCalledWith('new@example.test', 'Password123!');
    expect(await screen.findByText(/pending email change for new@example.test/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /cancel/i }));
    expect(service.cancel).toHaveBeenCalled();
    expect(await screen.findByText(/email change cancelled/i)).toBeInTheDocument();
  });

  it('keeps the profile action visible, enables valid edits, and omits duplicate status and raw ID', async () => {
    const user = userEvent.setup(); render(<SettingsPage />);
    const save = screen.getByRole('button', { name: 'Save Changes' });
    expect(save).toHaveClass('axon-button--primary');
    expect(save).toBeEnabled();
    expect(screen.getByText('Acme')).toHaveClass('profile-readonly-value');
    expect(screen.queryByText('secret-user-id')).not.toBeInTheDocument();
    expect(await screen.findByText('Not verified')).toBeInTheDocument();
    expect(screen.getAllByText('Not verified')).toHaveLength(1);
    const name = screen.getByLabelText('Full name');
    await user.clear(name);
    expect(save).toBeDisabled();
    await user.type(name, 'Ada Lovelace');
    expect(save).toBeEnabled();
    await user.click(save);
    expect(service.update).toHaveBeenCalledWith('Ada Lovelace');
    expect(await screen.findByText('Profile updated successfully.')).toBeInTheDocument();
  });

  it('uses the account profile to show verified status once and hide the verification action', async () => {
    service.profile.mockResolvedValue({ data: { email: 'old@example.test', organization_name: 'Acme', email_verified_at: '2026-01-01T00:00:00Z' } });
    render(<SettingsPage />);
    expect(await screen.findByText('Verified')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Verify Email' })).not.toBeInTheDocument();
    expect(service.profile).toHaveBeenCalledTimes(1);
  });
});
