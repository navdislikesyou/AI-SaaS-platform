import React, { StrictMode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import ForgotPasswordPage from './ForgotPasswordPage';
import ResetPasswordPage from './ResetPasswordPage';

const service = vi.hoisted(() => ({ forgot: vi.fn(), reset: vi.fn() }));

vi.mock('../services/authService', () => ({
  forgotPassword: (...args) => service.forgot(...args),
  resetPassword: (...args) => service.reset(...args),
}));

vi.mock('./RecoveryLayout', () => ({
  default: ({ title, children }) => <main><h1>{title}</h1>{children}</main>,
}));

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname + location.search}</output>;
}

function renderPage(entry) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <LocationProbe />
      <Routes>
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/login" element={<p>Sign in page</p>} />
      </Routes>
    </MemoryRouter>
  );
}

describe('password recovery pages', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    service.forgot.mockResolvedValue({ data: { cooldown_seconds: 60 } });
    service.reset.mockResolvedValue({ data: { success: true } });
  });

  it('submits an email and shows the same non-enumerating success for eligible accounts', async () => {
    const user = userEvent.setup();
    renderPage('/forgot-password');
    await user.type(screen.getByLabelText(/work email/i), 'person@example.com');
    await user.click(screen.getByRole('button', { name: /send reset link/i }));
    expect(service.forgot).toHaveBeenCalledWith('person@example.com');
    expect(await screen.findByText(/if this address is eligible/i)).toBeInTheDocument();
  });

  it('keeps the forgot form available after a network failure', async () => {
    service.forgot.mockRejectedValue({ status: 0 });
    const user = userEvent.setup();
    renderPage('/forgot-password');
    await user.type(screen.getByLabelText(/work email/i), 'person@example.com');
    await user.click(screen.getByRole('button', { name: /send reset link/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/cannot reach the server/i);
    expect(screen.getByRole('button', { name: /send reset link/i })).toBeEnabled();
  });

  it('validates the email before requesting recovery', async () => {
    const user = userEvent.setup();
    renderPage('/forgot-password');
    await user.click(screen.getByRole('button', { name: /send reset link/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(/valid work email/i);
    expect(service.forgot).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText(/work email/i), 'not-an-email');
    await user.click(screen.getByRole('button', { name: /send reset link/i }));
    expect(service.forgot).not.toHaveBeenCalled();
  });

  it('shows only generic cooldown feedback and offers resend when cooldown is zero', async () => {
    const user = userEvent.setup();
    renderPage('/forgot-password');
    await user.type(screen.getByLabelText(/work email/i), 'person@example.com');
    await user.click(screen.getByRole('button', { name: /send reset link/i }));
    expect(await screen.findByText(/request another link in 60 seconds/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /send another link/i })).not.toBeInTheDocument();
    expect(service.forgot).toHaveBeenCalledTimes(1);
  });

  it('can request another link after the server reports no cooldown', async () => {
    service.forgot.mockResolvedValue({ data: { cooldown_seconds: 0 } });
    const user = userEvent.setup();
    renderPage('/forgot-password');
    await user.type(screen.getByLabelText(/work email/i), 'person@example.com');
    await user.click(screen.getByRole('button', { name: /send reset link/i }));
    await user.click(await screen.findByRole('button', { name: /send another link/i }));
    expect(service.forgot).toHaveBeenCalledTimes(2);
  });

  it('extracts the token once and removes it from the route URL before submission', async () => {
    const user = userEvent.setup();
    renderPage('/reset-password?token=one-time-secret&source=email');
    expect(screen.getByTestId('location')).toHaveTextContent('/reset-password');
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('one-time-secret'));
    await user.type(screen.getByLabelText(/^new password$/i), 'StrongPass1!');
    await user.type(screen.getByLabelText(/confirm new password/i), 'StrongPass1!');
    await user.click(screen.getByRole('button', { name: /update password/i }));
    expect(service.reset).toHaveBeenCalledWith('one-time-secret', 'StrongPass1!', 'StrongPass1!');
    expect(await screen.findByText(/password has been changed/i)).toBeInTheDocument();
    expect(localStorage.getItem('reset_token')).toBeNull();
    expect(sessionStorage.getItem('reset_token')).toBeNull();
  });

  it('retains a freshly navigated token through Strict Mode initialization and URL cleanup', async () => {
    const user = userEvent.setup();
    render(
      <StrictMode>
        <MemoryRouter initialEntries={['/reset-password?token=fresh-captured-token']}>
          <LocationProbe />
          <Routes><Route path="/reset-password" element={<ResetPasswordPage />} /></Routes>
        </MemoryRouter>
      </StrictMode>
    );
    expect(await screen.findByLabelText(/^new password$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/confirm new password/i)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/reset-password'));
    await user.type(screen.getByLabelText(/^new password$/i), 'StrongPass1!');
    await user.type(screen.getByLabelText(/confirm new password/i), 'StrongPass1!');
    expect(service.reset).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: /update password/i }));
    expect(service.reset).toHaveBeenCalledTimes(1);
    expect(service.reset).toHaveBeenCalledWith('fresh-captured-token', 'StrongPass1!', 'StrongPass1!');
    expect(await screen.findByText(/password has been changed/i)).toBeInTheDocument();
  });

  it('handles missing and invalid links without displaying the token', async () => {
    const missing = renderPage('/reset-password');
    expect(screen.getByRole('alert')).toHaveTextContent(/needs a reset link/i);
    expect(service.reset).not.toHaveBeenCalled();
    missing.unmount();

    service.reset.mockRejectedValue({ status: 400 });
    const user = userEvent.setup();
    renderPage('/reset-password?token=expired-secret');
    await user.type(screen.getByLabelText(/^new password$/i), 'StrongPass1!');
    await user.type(screen.getByLabelText(/confirm new password/i), 'StrongPass1!');
    await user.click(screen.getByRole('button', { name: /update password/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/invalid, expired, or already used/i);
    expect(screen.queryByText('expired-secret')).not.toBeInTheDocument();
  });

  it('rejects weak and mismatched passwords before calling the service', async () => {
    const user = userEvent.setup();
    renderPage('/reset-password?token=one-time-secret');
    await user.type(screen.getByLabelText(/^new password$/i), 'weakpass');
    await user.type(screen.getByLabelText(/confirm new password/i), 'weakpass');
    await user.click(screen.getByRole('button', { name: /update password/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(/uppercase and lowercase/i);
    expect(service.reset).not.toHaveBeenCalled();
    await user.clear(screen.getByLabelText(/^new password$/i));
    await user.type(screen.getByLabelText(/^new password$/i), 'StrongPass1!');
    await user.click(screen.getByRole('button', { name: /update password/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(/passwords do not match/i);
    expect(service.reset).not.toHaveBeenCalled();
  });

  it('toggles each password field independently without submitting', async () => {
    const user = userEvent.setup();
    renderPage('/reset-password?token=one-time-secret');
    const password = screen.getByLabelText(/^new password$/i);
    const confirmation = screen.getByLabelText(/confirm new password/i);
    expect(password).toHaveAttribute('type', 'password');
    expect(confirmation).toHaveAttribute('type', 'password');
    await user.click(screen.getByRole('button', { name: /show new password/i }));
    expect(password).toHaveAttribute('type', 'text');
    expect(confirmation).toHaveAttribute('type', 'password');
    await user.click(screen.getByRole('button', { name: /show confirm password/i }));
    expect(confirmation).toHaveAttribute('type', 'text');
    await user.click(screen.getByRole('button', { name: /hide new password/i }));
    expect(password).toHaveAttribute('type', 'password');
    expect(confirmation).toHaveAttribute('type', 'text');
    expect(service.reset).not.toHaveBeenCalled();
  });

  it('prevents duplicate reset requests while one is in flight', async () => {
    let finish;
    service.reset.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    const user = userEvent.setup();
    renderPage('/reset-password?token=one-time-secret');
    await user.type(screen.getByLabelText(/^new password$/i), 'StrongPass1!');
    await user.type(screen.getByLabelText(/confirm new password/i), 'StrongPass1!');
    await user.click(screen.getByRole('button', { name: /update password/i }));
    expect(screen.getByRole('button', { name: /updating/i })).toBeDisabled();
    expect(service.reset).toHaveBeenCalledTimes(1);
    finish({ data: { success: true } });
    await waitFor(() => expect(screen.getByText(/password has been changed/i)).toBeInTheDocument());
  });
});
