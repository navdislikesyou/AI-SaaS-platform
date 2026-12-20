import React from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, expect, it, vi } from 'vitest';

import ForgotPasswordPage from './ForgotPasswordPage';

const forgot = vi.hoisted(() => vi.fn());
vi.mock('../services/authService', () => ({ forgotPassword: forgot }));
vi.mock('./RecoveryLayout', () => ({ default: ({ children }) => <main>{children}</main> }));

beforeEach(() => {
  forgot.mockReset();
  forgot.mockResolvedValue({ data: { cooldown_seconds: 60 } });
});

it('validates the address before making a recovery request', async () => {
  const user = userEvent.setup();
  render(<MemoryRouter><ForgotPasswordPage /></MemoryRouter>);
  await user.type(screen.getByLabelText(/work email/i), 'not-an-email');
  await user.click(screen.getByRole('button', { name: /send reset link/i }));
  expect(forgot).not.toHaveBeenCalled();
  expect(screen.getByLabelText(/work email/i)).toBeInvalid();
});

it('shows generic confirmation and fixed resend cooldown', async () => {
  const user = userEvent.setup();
  render(<MemoryRouter><ForgotPasswordPage /></MemoryRouter>);
  await user.type(screen.getByLabelText(/work email/i), 'person@example.com');
  await user.click(screen.getByRole('button', { name: /send reset link/i }));
  expect(await screen.findByText(/if this address is eligible/i)).toBeInTheDocument();
  expect(screen.getByText(/another link in 60 seconds/i)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /send another link/i })).not.toBeInTheDocument();
  expect(screen.getByRole('link', { name: /return to sign in/i })).toHaveAttribute('href', '/login');
});

it('allows a second generic request after a zero-second cooldown', async () => {
  forgot.mockResolvedValue({ data: { cooldown_seconds: 0 } });
  const user = userEvent.setup();
  render(<MemoryRouter><ForgotPasswordPage /></MemoryRouter>);
  await user.type(screen.getByLabelText(/work email/i), 'person@example.com');
  await user.click(screen.getByRole('button', { name: /send reset link/i }));
  await user.click(await screen.findByRole('button', { name: /send another link/i }));
  expect(forgot).toHaveBeenCalledTimes(2);
});
