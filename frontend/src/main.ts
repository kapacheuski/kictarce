import { mount } from 'svelte';
import './app.css';
import AuthGate from './AuthGate.svelte';

const path = window.location.pathname.replace(/\/+$/, '') || '/';
const page = path === '/library' ? 'library' : 'viewer';

const app = mount(AuthGate, {
  target: document.getElementById('app')!,
  props: { page },
});

export default app;
