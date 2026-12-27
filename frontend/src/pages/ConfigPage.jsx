import { api } from "../api.js";
import { Card, ErrorBanner, Loading, PageHeader } from "../components/ui.jsx";
import { usePolling } from "../hooks/usePolling.js";

export default function ConfigPage() {
  const { data, error, loading } = usePolling(() => api.config(), [], 0);

  if (loading && !data) return <Loading />;
  if (!data) return <ErrorBanner error={error} />;

  return (
    <div>
      <PageHeader
        title="Configuration"
        subtitle={
          <>
            Read-only view of <span className="font-mono">{data.path}</span>. Edit the YAML file and restart to change
            it.
          </>
        }
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-4">
        <div className="space-y-6">
          <Card className="p-4">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">Datasources</h2>
            <ul className="space-y-3">
              {data.datasources.map((d) => (
                <li key={d.name}>
                  <div className="font-mono text-sm font-medium">{d.name}</div>
                  <div className="break-all font-mono text-xs text-slate-500">{d.url}</div>
                  {d.description && <div className="mt-0.5 text-xs text-slate-500">{d.description}</div>}
                </li>
              ))}
            </ul>
          </Card>
          <Card className="p-4">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">Check types</h2>
            <div className="flex flex-wrap gap-1.5">
              {data.check_types.map((c) => (
                <span key={c} className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700">
                  {c}
                </span>
              ))}
            </div>
          </Card>
          <Card className="p-4">
            <h2 className="mb-2 text-sm font-semibold text-slate-900">Tables</h2>
            <ul className="space-y-1 text-sm">
              {data.tables.map((t) => (
                <li key={t.key}>
                  <a href={`#${t.key}`} className="font-mono text-slate-700 hover:underline">
                    {t.key}
                  </a>
                  <span className="text-xs text-slate-400"> ({t.checks} checks)</span>
                </li>
              ))}
            </ul>
          </Card>
        </div>

        <div className="space-y-6 lg:col-span-3">
          {data.tables.map((t) => (
            <Card key={t.key} className="overflow-hidden">
              <div id={t.key} className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
                <span className="font-mono text-sm font-semibold">{t.key}</span>
                <span className="text-xs text-slate-500">datasource: {t.datasource}</span>
              </div>
              <pre className="overflow-x-auto bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100">
                {t.raw_yaml}
              </pre>
            </Card>
          ))}
        </div>
      </div>
    </div>
  );
}
