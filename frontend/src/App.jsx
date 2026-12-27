import { Link, Route, Routes } from "react-router";
import Layout from "./components/Layout.jsx";
import ConfigPage from "./pages/ConfigPage.jsx";
import HealthGrid from "./pages/HealthGrid.jsx";
import IncidentDetail from "./pages/IncidentDetail.jsx";
import Incidents from "./pages/Incidents.jsx";
import TableDetail from "./pages/TableDetail.jsx";

function NotFound() {
  return (
    <div className="py-20 text-center">
      <p className="text-slate-500">Page not found.</p>
      <Link to="/" className="mt-2 inline-block text-sm font-medium text-slate-900 underline">
        Back to table health
      </Link>
    </div>
  );
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<HealthGrid />} />
        <Route path="tables/:key" element={<TableDetail />} />
        <Route path="incidents" element={<Incidents />} />
        <Route path="incidents/:id" element={<IncidentDetail />} />
        <Route path="config" element={<ConfigPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
