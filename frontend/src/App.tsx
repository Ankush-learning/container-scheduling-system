import React from 'react';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { Layout } from './components/Layout';
import { ModeProvider } from './context/ModeContext';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { ConfigPage } from './pages/ConfigPage';
import { ExperimentsPage } from './pages/ExperimentsPage';
import { OverviewPage } from './pages/OverviewPage';
import { SchedulerPage } from './pages/SchedulerPage';
import { VisualizerPage } from './pages/VisualizerPage';

export const App: React.FC = () => {
  return (
    <ModeProvider>
      <BrowserRouter>
        <Layout>
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/visualizer" element={<VisualizerPage />} />
            <Route path="/scheduler" element={<SchedulerPage />} />
            <Route path="/experiments" element={<ExperimentsPage />} />
            <Route path="/analytics" element={<AnalyticsPage />} />
            <Route path="/config" element={<ConfigPage />} />
          </Routes>
        </Layout>
      </BrowserRouter>
    </ModeProvider>
  );
};

export default App;
