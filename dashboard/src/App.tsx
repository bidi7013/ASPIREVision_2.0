import { HashRouter, Navigate, Route, Routes } from 'react-router';
import { ToastProvider } from './lib/toasts';
import { JobsProvider } from './lib/jobs';
import { Shell } from './components/Shell';
import { RunsPage } from './pages/RunsPage';
import { RunPage } from './pages/RunPage';
import { NewRunPage } from './pages/NewRunPage';
import { VideosPage } from './pages/VideosPage';

export default function App() {
  return (
    <HashRouter>
      <ToastProvider>
        <JobsProvider>
          <Shell>
            <Routes>
              <Route path="/" element={<RunsPage />} />
              <Route path="/new" element={<NewRunPage />} />
              <Route path="/videos" element={<VideosPage />} />
              <Route path="/runs/:runId" element={<RunPage />} />
              <Route path="/runs/:runId/:tab" element={<RunPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Shell>
        </JobsProvider>
      </ToastProvider>
    </HashRouter>
  );
}
