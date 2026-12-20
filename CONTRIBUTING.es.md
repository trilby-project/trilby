> [English](CONTRIBUTING.md) | **Español**

# Cómo colaborar en Trilby

Gracias por tu interés en contribuir a **Trilby**. Para mantener el código liviano, portable y fácil de mantener en Linux y sistemas UNIX-like, leé estas reglas antes de abrir un Pull Request.

---

## 1. Flujo de trabajo (Fork + Pull Request)

1. **Alinear cambios grandes primero:** antes de programar un nuevo subcomando, protocolo o refactor grande, abrí un **Issue en GitHub** explicando el problema y la propuesta técnica para acordar el diseño antes de escribir código.
2. **Fork y rama propia:** hacé un *fork* del repositorio, creá una rama enfocada (ej. `feat/extract-flac-tags` o `fix/check-vaapi-node`) y mantené commits chicos y claros.
3. **CI en verde obligatorio:** todo Pull Request debe pasar la suite automática de pruebas (`pytest`) y la compilación del RPM en Fedora dentro de GitHub Actions.

---

## 2. Reglas de Arquitectura (No Negociables)

### A. Cero dependencias externas en el núcleo Python
- El núcleo de la CLI (`src/trilby/`) corre estrictamente sobre la **biblioteca estándar de Python 3.10+**.
- No agregar paquetes Python de terceros a `[project.dependencies]` en `pyproject.toml`.
- Los motores pesados de IA o audio (como `faster-whisper` o `DeepFilterNet`) deben seguir siendo opcionales y aislados bajo `~/.local/share/trilby/` mediante `--install-env`.

### B. Solo licencias permisivas (Apache 2.0 / MIT / BSD)
- Trilby se distribuye bajo **Apache License 2.0**.
- Todas las contribuciones y librerías/binarios integrados deben usar licencias permisivas (**Apache 2.0, MIT, BSD, ISC**). No se acepta código ni dependencias GPL/AGPL copyleft en el núcleo del proyecto.

### C. Abstracción de SO y Portabilidad UNIX-like
- **Separar adaptadores específicos de SO de la lógica portable:**
  - Las integraciones exclusivas de Linux (**PipeWire**, **Podman**, **Cockpit**, **V4L2**, **VA-API**) deben mantenerse aisladas en sus propios módulos/adaptadores.
  - La orquestación central de `trilby hub` (API HTTP de MediaMTX `:9997`, panel web independiente `:8765`, relays RTMP, configuración de cámaras) debe permanecer **100 % portable en sistemas UNIX-like** (sin llamadas rígidas a `systemd` ni rutas exclusivas de Linux dentro del controlador portable).
- **Contratos limpios y tipados:** priorizar `dataclasses`, firmas explícitas y esquemas JSON claros (salidas `--json` y contratos MCP) para facilitar pruebas y una eventual migración de módulos a binarios compilados.

### D. Disciplina en CLI y Documentación
- Los mensajes `--help`, errores de CLI y la documentación principal (`README.md`, `docs/manual/TRILBY_MANUAL.md`) se mantienen en **inglés** (con espejo en español `.es.md` cuando corresponda).
- **Sin vaporware:** no documentar ni anunciar funciones que no estén implementadas y probadas.
- **Mantener MCP y docs sincronizados:** si agregás una opción de CLI o una herramienta MCP, actualizá `tests/` y las secciones correspondientes en `README.md` / `README.es.md`.

---

## 3. Correr las pruebas localmente

```bash
# Correr pytest con uv (sin instalar nada globalmente)
PYTHONPATH=src uv run --no-project --with pytest pytest -v

# O con pytest del sistema en Fedora
PYTHONPATH=src pytest -v
```

---

## 4. Licencia de las Contribuciones

Al enviar un Pull Request, aceptás que tus contribuciones queden licenciadas bajo la **Apache License 2.0** del proyecto (ver [LICENSE](LICENSE)).
