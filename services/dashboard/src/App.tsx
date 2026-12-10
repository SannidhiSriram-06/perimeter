import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import Layout from './Layout';
import { RequireRole, homeFor } from './auth/RequireRole';
import { useAuth } from './auth/AuthContext';
import { ArtDefs } from './components/art';
import Login from './pages/Login';
import AdminHome from './pages/AdminHome';
import OnCallPage from './pages/OnCallPage';
import ServicesPage from './pages/ServicesPage';
import DirectoryPage from './pages/admin/DirectoryPage';
import EvaluationPage from './pages/admin/EvaluationPage';
import IncidentDetail from './pages/admin/IncidentDetail';
import IncidentsPage from './pages/admin/IncidentsPage';
import ReviewPage from './pages/admin/ReviewPage';
import TeamPage from './pages/team/TeamPage';
import { ThemeProvider } from './theme';

// The public site is mostly drawn markup, so it loads on demand and stays out of the app bundle.
const HomePage = lazy(() => import('./site/pages/HomePage'));
const ProductPage = lazy(() => import('./site/pages/ProductPage'));
const ArchitecturePage = lazy(() => import('./site/pages/ArchitecturePage'));
const SecurityPage = lazy(() => import('./site/pages/SecurityPage'));
const DocsPage = lazy(() => import('./site/pages/DocsPage'));
const SelfHostPage = lazy(() => import('./site/pages/SelfHostPage'));
const OpenSourcePage = lazy(() => import('./site/pages/OpenSourcePage'));

function Index() {
  const auth = useAuth();
  return <Navigate to={auth.role ? homeFor(auth.role) : '/login'} replace />;
}

// To add a page: create it in src/pages and add a <Route> inside the matching guard below.
export default function App() {
  return (
    <ThemeProvider>
      <ArtDefs />
      <Suspense fallback={null}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/product" element={<ProductPage />} />
          <Route path="/architecture" element={<ArchitecturePage />} />
          <Route path="/security" element={<SecurityPage />} />
          <Route path="/docs" element={<DocsPage />} />
          <Route path="/self-host" element={<SelfHostPage />} />
          <Route path="/open-source" element={<OpenSourcePage />} />
          <Route path="/login" element={<Login />} />
          <Route element={<Layout />}>
            <Route element={<RequireRole role="admin" />}>
              <Route path="/admin" element={<AdminHome />} />
              <Route path="/admin/incidents" element={<IncidentsPage />} />
              <Route path="/admin/incidents/:id" element={<IncidentDetail />} />
              <Route path="/admin/services" element={<ServicesPage />} />
              <Route path="/admin/on-call" element={<OnCallPage />} />
              <Route path="/admin/directory" element={<DirectoryPage />} />
              <Route path="/admin/evaluation" element={<EvaluationPage />} />
              <Route path="/admin/incidents/:id/review" element={<ReviewPage />} />
            </Route>
            <Route element={<RequireRole role="team_member" />}>
              <Route path="/team" element={<TeamPage />} />
              <Route path="/team/services" element={<ServicesPage />} />
              <Route path="/team/on-call" element={<OnCallPage />} />
            </Route>
            <Route path="*" element={<Index />} />
          </Route>
        </Routes>
      </Suspense>
    </ThemeProvider>
  );
}
