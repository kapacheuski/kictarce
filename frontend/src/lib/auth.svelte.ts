import {
  AUTH_REQUIRED_EVENT,
  fetchAuthMe,
  loginRequest,
  logoutRequest,
  setupRequest,
} from './authApi';
import type { AuthUser } from './types';

class AuthState {
  enabled = $state(false);
  user = $state<AuthUser | null>(null);
  ready = $state(false);
  needsSetup = $state(false);
  error = $state('');
  passwordDialogOpen = $state(false);
  usersDialogOpen = $state(false);
  private _listening = false;

  get authenticated(): boolean {
    return !!this.user;
  }

  get isAdmin(): boolean {
    return this.user?.role === 'admin';
  }

  get canImport(): boolean {
    return !this.enabled || this.isAdmin;
  }

  async init(): Promise<void> {
    if (!this._listening && typeof window !== 'undefined') {
      this._listening = true;
      window.addEventListener(AUTH_REQUIRED_EVENT, () => {
        if (this.enabled && this.user) {
          this.user = null;
          this.passwordDialogOpen = false;
          this.usersDialogOpen = false;
        }
      });
    }
    try {
      const me = await fetchAuthMe();
      this.enabled = me.authEnabled;
      this.needsSetup = !!me.authEnabled && !!me.needsSetup;
      if (me.authEnabled) {
        this.user = me.authenticated ? me.user : null;
      } else {
        this.user = null;
      }
    } catch (err) {
      this.error = (err as Error).message;
    } finally {
      this.ready = true;
    }
  }

  async login(username: string, password: string): Promise<void> {
    const res = await loginRequest(username, password);
    this.enabled = true;
    this.needsSetup = false;
    this.user = res.user;
    this.error = '';
  }

  async setup(username: string, password: string): Promise<void> {
    const res = await setupRequest(username, password);
    this.enabled = true;
    this.needsSetup = false;
    this.user = res.user;
    this.error = '';
  }

  async logout(): Promise<void> {
    try {
      await logoutRequest();
    } catch {}
    this.user = null;
    this.passwordDialogOpen = false;
    this.usersDialogOpen = false;
    // Reset the viewer state and close any open SSE stream cleanly.
    window.location.assign('/');
  }
}

export const auth = new AuthState();
