import { mount } from 'svelte';
import './app.css';
import App from './App.svelte';
import LibraryApp from './LibraryApp.svelte';

const path = window.location.pathname.replace(/\/+$/, '') || '/';
const Root = path === '/library' ? LibraryApp : App;

const app = mount(Root, {
  target: document.getElementById('app')!,
});

export default app;
