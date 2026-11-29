import '../../docs/design/tokens.css';
import './styles/fonts.css';
import './styles/shell.css';
import './styles/workspace.css';
import './styles/newapp.css';
import { mount } from 'svelte';
import App from './App.svelte';
import { createApi } from './api';

mount(App, { target: document.getElementById('app')!, props: { api: createApi() } });
