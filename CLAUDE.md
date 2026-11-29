# Vortexs Clips — contexto para Claude Code

Programa de Windows en **Python/tkinter** (con ffmpeg y yt-dlp) de **Vortexs** (VALORANT, Twitch) que saca de sus VODs las rondas con 3+ kills, ACE y clutches usando los datos oficiales de cada partida (HenrikDev API, clave HDEV gratuita) y genera: vídeo horizontal, vídeo vertical 9:16 estilo TikTok (juego a toda la altura recortado al centro y su cámara arriba, centrada), clips sueltos por jugada y subtítulos. Habla siempre en **español**.

## Cómo trabaja el dueño
- Sus VODs duran ~7 h y mezclan VALORANT con charla y pausas.
- Sincronización: automática por killfeed y manual; el log de delay de Vortexs Live (`%APPDATA%\VortexsLive\delay_log.csv`) ayuda a cuadrar al segundo. En el SoloQ Challenge (21/11/2026) un desfase de 28,8 s aplicado a todas las partidas salió bien.
- No quiere rótulos 3K/4K/ACE dentro de los vídeos; sí una barra de progreso con lo que está haciendo.
- La interfaz sigue el estilo de Vortexs Live.
- Subida a Google Drive: carpeta compartida «Vortexs Clips» con subcarpetas por fecha (dd-mm-aaaa), **solo con botón y confirmación**, nunca automática.
- Lo usa en el PC desde el que streamea (NVIDIA) y en un portátil con red de trabajo que no deja instalar Google Drive para ordenador.

## Versiones
- Publicar una versión: subir `VERSION` en `version.py` y hacer push a `main` → `.github/workflows/release.yml` crea la Release con el instalador (`installer.iss`); la app se actualiza sola (`updater.py`).
- Otros workflows: `captura.yml` (capturas de la interfaz) y `prueba-real.yml` (prueba con datos reales).

## Relacionado
- Vortexs Live (`manuelferjo/VortexsLive`): su app de delay/multistream.
- Vortexs Post (privado `manuelferjo/VortexsPost`): su app de subidas; conectarla con Vortexs Clips no es prioridad.
