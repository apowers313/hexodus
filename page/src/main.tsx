import { createRoot } from 'react-dom/client';
import { Page } from './page.tsx';
import './style.css';
import './controls.css';
import { prepareInstall } from './ui/install.ts';
import { showLook } from './ui/look.ts';

showLook();
prepareInstall();
const root = document.getElementById('root');
if (root) createRoot(root).render(<Page />);
