import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import AccountEmailConfirmationPage from './AccountEmailConfirmationPage';

const service = vi.hoisted(() => ({ confirm: vi.fn(), current: vi.fn() }));
vi.mock('../services/authService', () => ({ authService: {
  confirmEmailChange: (...args) => service.confirm(...args),
  confirmCurrentEmail: (...args) => service.current(...args),
} }));
const session = vi.hoisted(() => ({ clear: vi.fn(), token: vi.fn(() => null) }));
vi.mock('../services/api', () => ({
  clearAccessToken: (...args) => session.clear(...args),
  getAccessToken: (...args) => session.token(...args),
}));

const renderPage = (path, props = {}) => render(
  <MemoryRouter initialEntries={[path]}><AccountEmailConfirmationPage {...props} /></MemoryRouter>
);

describe('AccountEmailConfirmationPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    session.token.mockReturnValue(null);
  });

  it('confirms a current email without clearing the authenticated session', async () => {
    service.current.mockResolvedValue({ message: 'Email address verified.' });
    const user = userEvent.setup(); renderPage('/confirm?token=current-token', { current: true });
    await user.click(screen.getByRole('button', { name: /confirm/i }));
    expect(service.current).toHaveBeenCalledWith('current-token');
    expect(await screen.findByText(/email address verified/i)).toBeInTheDocument();
  });

  it('shows partial dual-confirmation progress and preserves the token-free URL', async () => {
    service.confirm.mockResolvedValue({ message: 'Confirmation accepted; another step is required.', data: { confirmed: false } });
    const user = userEvent.setup(); renderPage('/confirm?token=new-token');
    await user.click(screen.getByRole('button', { name: /confirm/i }));
    expect(service.confirm).toHaveBeenCalledWith('new-token', undefined);
    expect(await screen.findByText(/another step is required/i)).toBeInTheDocument();
    expect(screen.getByText(/one of two email confirmations complete/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/email confirmation progress/i)).toBeInTheDocument();
    expect(window.location.search).toBe('');
  });

  it('reports expired or invalid links', async () => {
    service.confirm.mockRejectedValue(Object.assign(new Error('This confirmation link is invalid or expired.'), { status: 400 }));
    const user = userEvent.setup(); renderPage('/confirm?token=expired-token');
    await user.click(screen.getByRole('button', { name: /confirm/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/invalid, expired, or already used/i);
  });

  it('prompts for reauthentication only when the backend requires it', async () => {
    service.confirm
      .mockRejectedValueOnce({ status: 401 })
      .mockResolvedValueOnce({ message: 'Email change completed.', data: { confirmed: true } });
    const user = userEvent.setup(); renderPage('/confirm-email-change?token=legacy-token');
    expect(screen.queryByLabelText(/current password/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /confirm securely/i }));
    await user.type(await screen.findByLabelText(/current password/i), 'Password123!');
    await user.click(screen.getByRole('button', { name: /confirm with password/i }));
    await waitFor(() => expect(service.confirm).toHaveBeenLastCalledWith('legacy-token', 'Password123!'));
    expect(session.clear).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('link', { name: /continue to login/i })).toHaveAttribute('href', '/login');
  });

  it('keeps the current-email session and offers Settings when signed in', async () => {
    session.token.mockReturnValue('in-memory-access');
    service.current.mockResolvedValue({ message: 'Email address verified.' });
    const user = userEvent.setup(); renderPage('/verify-current-email?token=current-token', { current: true });
    await user.click(screen.getByRole('button', { name: /confirm securely/i }));
    expect(await screen.findByRole('link', { name: /continue to settings/i })).toHaveAttribute('href', '/settings');
    expect(session.clear).not.toHaveBeenCalled();
  });

  it('shows a missing-token state without calling the backend', () => {
    renderPage('/confirm-email-change');
    expect(screen.getByRole('alert')).toHaveTextContent(/needs a confirmation link/i);
    expect(service.confirm).not.toHaveBeenCalled();
  });
});
