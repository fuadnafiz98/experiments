import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import './index.css';
import '@/components/sodium/styles.css';
import {SodiumPortalProvider} from '@/lib/sodium/portal';
import {Guide} from '@/app/guide';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <SodiumPortalProvider>
      <Guide/>
    </SodiumPortalProvider>
  </StrictMode>,
);
