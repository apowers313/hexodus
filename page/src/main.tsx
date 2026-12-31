import { createRoot } from 'react-dom/client';
import { Page } from './page.tsx';
import './style.css';
import './controls.css';
import { showLook } from './ui/look.ts';

showLook();
const root = document.getElementById('root');
if (root) createRoot(root).render(<Page />);
