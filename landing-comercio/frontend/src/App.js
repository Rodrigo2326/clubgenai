import { useState, useEffect, useRef } from "react";
import { BrowserRouter, Routes, Route, Link } from "react-router-dom";
import {
  ArrowRight, ArrowUpRight, BarChart3, BookOpen, Boxes, Check,
  ChevronDown, CircleDot, ClipboardCheck, CloudUpload, FileText,
  Globe2, Menu, Network, Plane, Search, ShieldCheck, Sparkles, X,
} from "lucide-react";
import "@/App.css";

// Ruta del servidor Express: si ya hay sesion entra al chat, si no lanza
// el login de Google. Es navegacion real, no del router de React.
const agentPath = "/entrar";

const capabilities = [
  [Search, "Consultas aduaneras", "Resuelve consultas relacionadas con procedimientos y operaciones aduaneras."],
  [BookOpen, "Análisis normativo", "Encuentra y analiza información relevante dentro de la base de conocimiento."],
  [FileText, "Análisis de documentos", "Permite consultar información contenida en documentos PDF y otros archivos."],
  [Globe2, "Importaciones y exportaciones", "Ayuda a analizar escenarios relacionados con operaciones internacionales."],
  [BarChart3, "Clasificación y aranceles", "Consulta información sobre clasificación arancelaria y obligaciones aplicables."],
  [ShieldCheck, "Análisis de riesgos", "Identifica posibles puntos de atención en una operación de comercio exterior."],
];

const workflow = ["Plantea tu consulta", "El agente analiza", "Consulta la base de conocimiento", "Identifica información relevante", "Genera una respuesta estructurada"];
const profiles = [
  [Boxes, "Importadores", "Anticipa requisitos y puntos críticos antes de mover tu mercancía."],
  [Plane, "Exportadores", "Explora normativa y documentación para operar con mayor claridad."],
  [ShieldCheck, "Agencias de aduanas", "Centraliza conocimiento para acompañar cada operación."],
  [Network, "Empresas logísticas", "Conecta decisiones operativas con información especializada."],
];

function Brand({ location = "header" }) {
  return <Link to="/" className="brand" data-testid={`brand-home-link-${location}`}>
    <span className="brand-mark"><span>RCA</span><i /></span>
    <span><strong>RCA Technologies</strong><small>AI Trade Intelligence</small></span>
  </Link>;
}

function Header() {
  const [open, setOpen] = useState(false);
  const nav = [["Soluciones", "#capacidades"], ["¿Cómo funciona?", "#como-funciona"], ["Capacidades", "#capacidades"], ["Recursos", "#documentos"]];
  return <header className="site-header" data-testid="landing-header">
    <div className="shell header-inner"><Brand />
      <nav className={open ? "main-nav open" : "main-nav"} data-testid="main-navigation">
        {nav.map(([label, href]) => <a key={label} href={href} onClick={() => setOpen(false)} data-testid={`nav-${label.toLowerCase().replaceAll(" ", "-")}`}>{label}</a>)}
        <a href={agentPath} className="mobile-agent-link" data-testid="mobile-agent-link">Iniciar sesión</a>
      </nav>
      <div className="header-actions"><a href={agentPath} className="login-link" data-testid="login-link">Iniciar sesión</a><a href={agentPath} className="button button-small" data-testid="header-agent-button">Probar el agente <ArrowUpRight size={15} /></a></div>
      <button className="menu-toggle" onClick={() => setOpen(!open)} aria-label="Abrir menú" data-testid="mobile-menu-button">{open ? <X /> : <Menu />}</button>
    </div>
  </header>;
}

// Robot 3D del sitio corporativo.
//
// Se usa @splinetool/runtime directamente en vez del envoltorio de React:
// @splinetool/react-spline v4 declara `next` como peer dependency y no monta
// nada fuera de Next.js. El runtime es agnostico del framework.
//
// El modulo se importa de forma diferida: pesa cerca de 2 MB y no debe
// retrasar el primer pintado del hero.
function RobotHero() {
  const canvasRef = useRef(null);
  const [estado, setEstado] = useState("cargando");

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    let app = null;
    let cancelado = false;

    import("@splinetool/runtime")
      .then(({ Application }) => {
        if (cancelado) return null;
        app = new Application(canvas);
        return app.load("https://prod.spline.design/kZDDjO5HuC9GJUM2/scene.splinecode");
      })
      .then(() => { if (!cancelado) setEstado("listo"); })
      .catch((e) => {
        console.error("No se pudo cargar la escena 3D:", e);
        if (!cancelado) setEstado("error");
      });

    return () => {
      cancelado = true;
      if (app && typeof app.dispose === "function") app.dispose();
    };
  }, []);

  return <div className={`robot-stage estado-${estado}`} data-testid="agent-visualization">
    <canvas ref={canvasRef} aria-label="Robot de automatizacion inteligente" />
    {estado === "cargando" && <div className="robot-loading" aria-hidden="true" />}
  </div>;
}

function Landing() {
  return <div className="landing-page"><Header />
    <main>
      <section className="hero section-dark" data-testid="hero-section"><div className="hero-grid" />
        <div className="shell hero-content"><div className="hero-copy"><div className="eyebrow"><span className="eyebrow-line" /> AI-POWERED TRADE INTELLIGENCE</div><h1>Inteligencia artificial para el <em>comercio exterior</em></h1><p className="hero-text">Analiza normativa, documentos y operaciones de comercio exterior con un agente de IA especializado.</p><div className="hero-actions"><a href={agentPath} className="button" data-testid="hero-agent-button">Consultar al agente <ArrowRight size={17} /></a><a href="#como-funciona" className="text-link" data-testid="hero-platform-link">Conocer la plataforma <ArrowDownIcon /></a></div><div className="trust-line"><span><Check size={14} /> Base de conocimiento especializada</span><span><Check size={14} /> Respuestas con referencias</span></div></div><RobotHero /></div>
      </section>

      <section className="complexity section-light" data-testid="complexity-section"><div className="shell split-heading"><div><div className="eyebrow dark"><span className="eyebrow-line" /> EL RETO OPERATIVO</div><h2>Información dispersa.<br /><em>Decisiones complejas.</em></h2></div><p>El comercio exterior requiere consultar normativa, procedimientos, documentos y múltiples fuentes de información. RCA Technologies reúne ese contexto para ayudarte a analizar cada operación.</p></div><div className="shell convergence"><div className="source-list">{["Normativa", "Documentos", "Aranceles", "Procedimientos", "Operaciones", "Regulaciones"].map((x, i) => <div className={`source source-${i}`} key={x}><span className="source-dot" />{x}</div>)}</div><div className="convergence-core"><div className="core-ring"><Sparkles size={22} /></div><strong>AI TRADE<br />AGENT</strong><small>CONTEXT + CLARITY</small></div><div className="structured"><Check size={16} /><span><b>Respuesta estructurada</b><small>Con información relevante</small></span></div></div></section>

      <section className="capabilities section-dark" id="capacidades" data-testid="capabilities-section"><div className="shell"><div className="section-intro"><div><div className="eyebrow"><span className="eyebrow-line" /> CAPACIDADES</div><h2>Un agente especializado<br /><em>en comercio exterior</em></h2></div><p>Una capa inteligente de apoyo para comprender mejor tus operaciones, documentos y obligaciones.</p></div><div className="capability-grid">{capabilities.map(([Icon, title, text], i) => <article className="capability-card" key={title} data-testid={`capability-card-${i + 1}`}><span className="card-index">0{i + 1}</span><Icon size={23} /><h3>{title}</h3><p>{text}</p><ArrowUpRight size={17} className="card-arrow" /></article>)}</div></div></section>

      <section className="workflow section-light" id="como-funciona" data-testid="workflow-section"><div className="shell"><div className="eyebrow dark"><span className="eyebrow-line" /> CÓMO FUNCIONA</div><div className="section-intro workflow-heading"><h2>Del contexto a una<br /><em>respuesta más clara.</em></h2><p>El agente organiza la información para que puedas enfocar tu atención en la decisión.</p></div><div className="workflow-track">{workflow.map((step, i) => <div className="workflow-step" key={step} data-testid={`workflow-step-${i + 1}`}><span>{String(i + 1).padStart(2, "0")}</span><div className="step-line" /><b>{step}</b></div>)}</div></div></section>

      <section className="knowledge section-dark" data-testid="knowledge-section"><div className="shell knowledge-layout"><div><div className="eyebrow"><span className="eyebrow-line" /> BASE DE CONOCIMIENTO</div><h2>Una IA conectada a<br /><em>conocimiento especializado</em></h2><p>Conecta normativa, aduanas, procedimientos y documentos en un mismo espacio de análisis.</p><a href={agentPath} className="text-link" data-testid="knowledge-agent-link">Explorar el agente <ArrowRight size={16} /></a></div><div className="knowledge-orbit"><div className="orbit orbit-a" /><div className="orbit orbit-b" /><div className="knowledge-core"><Network size={22} /><b>AI TRADE<br />AGENT</b></div>{["Normativa", "Aduanas", "Aranceles", "Documentos", "Operaciones", "Procedimientos"].map((x, i) => <span className={`orbit-label label-${i}`} key={x}><CircleDot size={9} />{x}</span>)}</div></div></section>

      <section className="documents section-light" id="documentos" data-testid="documents-section"><div className="shell document-layout"><div><div className="eyebrow dark"><span className="eyebrow-line" /> INTELIGENCIA DOCUMENTAL</div><h2>Pregunta directamente<br />sobre tus <em>documentos</em></h2><p>Adjunta un PDF, consulta su contenido y recibe una respuesta con referencias a la información analizada.</p><a href={agentPath} className="button" data-testid="documents-agent-button">Consultar documentos <ArrowRight size={17} /></a></div><div className="document-flow"><div className="pdf-card"><FileText size={23} /><div><b>Resolución_aduanera.pdf</b><small>PDF · 2.4 MB · Analizado</small></div><Check size={16} /></div><div className="flow-arrow"><ChevronDown /></div><div className="analysis-card"><div className="analysis-icon"><Sparkles size={18} /></div><div><b>AI ANALYSIS</b><small>Extrayendo información relevante</small></div><span className="pulse" /></div><div className="flow-arrow"><ChevronDown /></div><div className="reference-card"><div className="quote-mark">“</div><div><b>Según la documentación analizada...</b><small><span>[01]</span> Resolución_aduanera.pdf · pág. 08</small><small><span>[02]</span> Procedimiento_operativo.pdf · pág. 14</small></div></div></div></div></section>

      <section className="profiles section-dark" data-testid="profiles-section"><div className="shell"><div className="eyebrow"><span className="eyebrow-line" /> PARA CADA OPERACIÓN</div><div className="section-intro"><h2>Diseñado para operaciones<br /><em>de comercio exterior</em></h2><p>Información especializada para los equipos que hacen posible el movimiento internacional.</p></div><div className="profile-grid">{profiles.map(([Icon, title, text], i) => <article className="profile-card" key={title} data-testid={`profile-card-${i + 1}`}><Icon size={23} /><h3>{title}</h3><p>{text}</p><span className="profile-number">0{i + 1}</span></article>)}</div></div></section>

      <section className="final-cta" data-testid="final-cta-section"><div className="cta-grid" /><div className="shell cta-content"><div className="eyebrow"><span className="eyebrow-line" /> RCA TECHNOLOGIES</div><h2>Convierte la información aduanera<br /><em>en decisiones más claras.</em></h2><p>Consulta, analiza y explora información especializada de comercio exterior con inteligencia artificial.</p><a href={agentPath} className="button button-bright" data-testid="final-agent-button">Probar el agente <ArrowUpRight size={17} /></a></div></section>
    </main><footer className="site-footer"><div className="shell footer-inner"><Brand location="footer" /><div className="footer-links"><a href="#capacidades" data-testid="footer-solutions-link">Soluciones</a><a href={agentPath} data-testid="footer-agent-link">Agente</a><a href="mailto:hola@rcatechnologies.com" data-testid="footer-contact-link">Contacto</a><a href="#" data-testid="footer-privacy-link">Privacidad</a><a href="#" data-testid="footer-terms-link">Términos</a></div><small>© 2025 RCA Technologies. Apoyo inteligente para decisiones de comercio exterior.</small></div></footer>
  </div>;
}

function ArrowDownIcon() { return <ChevronDown size={15} />; }

function AgentHandoff() { return <div className="handoff"><Brand /><div className="handoff-card"><div className="core-ring"><Sparkles size={22} /></div><h1>AGENTE COMERCIO INTERNACIONAL</h1><p>La interfaz del agente se conserva en su ruta actual. Este acceso queda preparado para conectarla sin modificar su lógica.</p><a href="/" className="text-link" data-testid="handoff-back-link">Volver a la página principal <ArrowRight size={16} /></a></div></div>; }

export default function App() { return <BrowserRouter><Routes><Route path="/" element={<Landing />} /><Route path="/agent" element={<AgentHandoff />} /><Route path="*" element={<Landing />} /></Routes></BrowserRouter>; }