import AppLayout from "@/components/layout/app-layout";
import EcommercePage from "@/pages/main/dashboard/ecommerce";
import Error404Page from "@/pages/main/pages/error-404";
import { READONLY } from "@/lib/readonly";
import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router";

const AspectsPage = lazy(() => import("@/pages/main/aspects"));
const UploadPage = lazy(() => import("@/pages/main/upload"));
const FlowPage = lazy(() => import("@/pages/main/flow"));

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<EcommercePage />} />
        <Route
          path="/aspects"
          element={
            <Suspense fallback={null}>
              <AspectsPage />
            </Suspense>
          }
        />
        <Route
          path="/flow"
          element={
            <Suspense fallback={null}>
              <FlowPage />
            </Suspense>
          }
        />
        {!READONLY && (
          <Route
            path="/upload"
            element={
              <Suspense fallback={null}>
                <UploadPage />
              </Suspense>
            }
          />
        )}
      </Route>
      <Route path="*" element={<Error404Page />} />
    </Routes>
  );
}
