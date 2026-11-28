import { MARKED, Outlined } from "./components/Outline";
import { HomePage } from "./pages/Home";
import { PageGuard } from "./components/PageGuard";
import { useEffect, useState } from "react";
import { CourseWorkspacePage } from "./pages/CourseWorkspace";
import { PetGallery } from "./pages/PetGallery";
import { NavIcon } from "./components/NavIcon";
import { LangSwitch } from "./components/LangSwitch";
import { applyLang, t, useLang } from "./i18n";
import { AssignmentDetailPage } from "./pages/AssignmentDetail";
import { AssignmentsPage } from "./pages/Assignments";
import { CoursesPage } from "./pages/Courses";
import { PracticePage } from "./pages/Practice";
import { ViewerPage } from "./pages/Viewer";
import { FilesPage } from "./pages/Files";
import { PetPage } from "./pages/Pet";
import { PetQuizPage } from "./pages/PetQuiz";
import { CompanionPage } from "./pages/Companion";
import { SettingsPage } from "./pages/Settings";
import { WelcomePage } from "./pages/Welcome";
import { api } from "./api";
import { UsagePage } from "./pages/Usage";

/** Hash routes keep the static build servable from any path without a router dependency. */
function useRoute(): string {
  const [route, setRoute] = useState(() => window.location.hash.slice(1).split("?")[0] || "/");
  useEffect(() => {
    const onHash = () => setRoute(window.location.hash.slice(1).split("?")[0] || "/");
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  return route;
}

// Learning first (owner, 2026-11-26): LINJA is a study system; the assignment helper is an extra.
const NAV = [
  { href: "#/", key: "nav.today", match: (r: string) => r === "/" },
  { href: "#/courses", key: "nav.courses", match: (r: string) => r.startsWith("/courses") || r.startsWith("/practice") },
  { href: "#/companion", key: "nav.companion", match: (r: string) => r === "/companion" },
  { href: "#/files", key: "nav.files", match: (r: string) => r === "/files" },
  { href: "#/assignments", key: "nav.assignments", match: (r: string) => r.startsWith("/assignments") },
  { href: "#/usage", key: "nav.usage", match: (r: string) => r === "/usage" },
  { href: "#/settings", key: "nav.settings", match: (r: string) => r === "/settings" },
];

const HOME = "linja.window.home";

function rememberHome(route: string): void {
  try {
    window.sessionStorage.setItem(HOME, route);
  } catch {
    // without storage the window just does not remember
  }
}

function homeOf(): string | null {
  try {
    return window.sessionStorage.getItem(HOME);
  } catch {
    return null;
  }
}

export function App() {
  const route = useRoute();
  useLang(); // everything below re-renders when the language changes
  // null = unknown yet; the wizard shows only when the backend says setup is not done.
  const [onboarded, setOnboarded] = useState<boolean | null>(null);
  useEffect(() => {
    api.settings().then(
      (s) => {
        setOnboarded(s.onboarded);
        applyLang(s.ui.language); // the backend's choice wins over what this browser remembers
      },
      () => setOnboarded(true),
    );
  }, []);
  const detail = route.match(/^\/assignments\/(\d+)$/);
  // The pet's quiz window: a plain page, no navigation (DESIGN §6, 2026-11-23).
  const petQuiz = route.match(/^\/pet-quiz\/(\d+)$/);
  if (petQuiz?.[1]) return <PetQuizPage id={Number(petQuiz[1])} />;
  // The pet window has no navigation chrome (it is a small transparent window in the shell).
  if (route.startsWith("/pet")) {
    document.documentElement.classList.add("pet-mode");
    return <PetPage />;
  }
  if (import.meta.env.DEV && route === "/dev/pet") return <PetGallery />;
  // The course window (DESIGN 课程窗口) has no navigation either: chat and slides fill it.
  const study = route.match(/^\/study\/(\d+)$/);
  // The course workspace (DESIGN 课程工作台, 2026-11-23): its own window, no navigation.
  // #/courses/<id> is the old address of the course page, now the same workspace.
  const workspace = study ?? route.match(/^\/courses\/(\d+)$/);
  if (workspace?.[1]) {
    rememberHome(`/study/${workspace[1]}`);
    return (
      <PageGuard reset={route}>
        <CourseWorkspacePage id={Number(workspace[1])} />
      </PageGuard>
    );
  }
  // A workspace window that was sent somewhere else (an old link, a stray back) returns to
  // its course instead of turning into a second Dashboard (owner, 2026-11-23).
  const home = homeOf();
  if (home && route !== "/viewer") {
    window.location.replace(`#${home}`);
    return null;
  }
  if (onboarded === false)
    return (
      <main className="content">
        <LangSwitch />
        <Outlined of={MARKED}>
          <WelcomePage onDone={() => setOnboarded(true)} />
        </Outlined>
      </main>
    );

  const drill = route.match(/^\/practice\/(\d+)$/);
  let page;
  if (detail?.[1]) page = <AssignmentDetailPage id={Number(detail[1])} />;
  else if (route === "/companion") page = <CompanionPage />;
  else if (drill?.[1]) page = <PracticePage id={Number(drill[1])} />;
  else if (route === "/courses") page = <CoursesPage />;
  else if (route === "/viewer") page = <ViewerPage />;
  else if (route === "/assignments") page = <AssignmentsPage />;
  else if (route === "/files") page = <FilesPage />;
  else if (route === "/usage") page = <UsagePage />;
  else if (route === "/settings") page = <SettingsPage />;
  else page = <HomePage />;

  return (
    <div className="shell">
      <nav className="nav" aria-label="LINJA">
        <span className="nav-brand">
          LINJA
        </span>
        <LangSwitch />
        {NAV.map((n) => (
          <a key={n.href} href={n.href} aria-current={n.match(route) ? "page" : undefined}>
            <NavIcon name={n.key} />
            <span>{t(n.key)}</span>
          </a>
        ))}
      </nav>
      <main className="content">
        <PageGuard reset={route}>{page}</PageGuard>
      </main>
    </div>
  );
}
