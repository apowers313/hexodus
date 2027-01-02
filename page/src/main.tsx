// first: the files of the screens are built on it
import './theme.css';
import './style.css';
import { createRoot } from 'react-dom/client';
import { Page } from './page.tsx';
import './controls.css';
import './ui/robot3d.css';
import { prepareInstall } from './ui/install.ts';
import { showLook } from './ui/look.ts';
import { listenToTaps } from './ui/tap.ts';

showLook();
prepareInstall();
listenToTaps();
const root = document.getElementById('root');
if (root) createRoot(root).render(<Page />);
