# SCI Consultores — AI Trade Intelligence Landing

## Original problem statement
Crear la página principal `/` de una plataforma de inteligencia artificial especializada en comercio exterior, aduanas, normativa, importaciones, exportaciones y documentación. La landing debe preceder al agente existente, conservar su lógica, conectar sus botones de acceso a la ruta actual, ser responsive y transmitir una identidad Enterprise SaaS + Customs Intelligence.

## Architecture decisions
- React Router mantiene `/` como landing y prepara `/agent` como punto de acceso sin modificar lógica de backend.
- La experiencia se construye con componentes React reutilizables, CSS responsive, SVG/iconos Lucide y datos estáticos para carga rápida.
- Se usan variables visuales navy, azul eléctrico, cyan, blanco, gris y acentos violetas; no se usan imágenes de robots ni APIs nuevas.
- El workspace inicial no contenía componentes ni rutas del agente; la ruta `/agent` queda como handoff preparado para conectar la implementación existente cuando esté disponible.

## Implemented
- Header con marca SCI Consultores, navegación por anclas, menú móvil y CTA.
- Hero con mockup conceptual del agente, consulta operativa, tags de análisis y fuentes conectadas.
- Secciones de complejidad, seis capacidades, proceso de cinco pasos, base de conocimiento orbital, análisis documental con referencias, cuatro perfiles empresariales y CTA final.
- Footer corporativo y ruta `/agent` de handoff con retorno a la landing.
- `data-testid` único en elementos interactivos y críticos.
- Validado con lint, build de producción, prueba visual desktop y flujo responsive móvil.

## Prioritized backlog
- P0: Conectar `/agent` con la implementación real del agente cuando sus archivos/ruta estén presentes en el proyecto.
- P1: Añadir enlaces reales para Privacidad, Términos y Contacto.
- P2: Incorporar métricas y contenido real de la base de conocimiento de SCI Consultores.

## Next tasks
- Confirmar la ruta definitiva del agente existente y reemplazar el handoff sin tocar su lógica.
- Añadir analítica de clics para CTA y navegación cuando estén definidos los requisitos de medición.