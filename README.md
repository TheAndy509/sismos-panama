# Sismos Panamá

Monitor de sismos de Panamá. Cada minuto revisa la página del [Instituto de Geociencias de la Universidad de Panamá](https://sismosgeociencias.up.ac.pa/) y, por cada sismo nuevo:

- envía una notificación al celular con [ntfy](https://ntfy.sh);
- hace que Alexa lo anuncie en voz alta con [Voice Monkey](https://voicemonkey.io): lugar, magnitud, profundidad, hora y si es preliminar o revisado;
- regenera un mapa web interactivo con los sismos del día, dividido por provincias, con gráficas de los más fuertes, de la magnitud a lo largo del día y de la profundidad.

Ejemplo de aviso:

> Nuevo sismo de magnitud 4.2, Panamá a 41 kilómetros al sur de Santiago. Profundidad 5 kilómetros. Hora 11:31 p. m. Estado preliminar.

Solo usa la biblioteca estándar de Python (3.9 o más reciente), sin dependencias.

## Archivos

| Archivo | Qué es |
|---|---|
| `sismos.py` | El script: lee la página, detecta sismos nuevos, avisa y genera el mapa |
| `plantilla.html` | Plantilla del mapa (Leaflet, con los límites de provincias de Natural Earth ya incluidos) |
| `vistos.json` | *(se genera, no se versiona)* Sismos ya avisados |
| `web/index.html` | *(se genera, no se versiona)* El mapa listo para servir |

## Uso

```bash
python3 sismos.py --test   # autoprueba, debe imprimir "ok"
python3 sismos.py          # una revisión
```

En la primera ejecución marca todos los sismos actuales como vistos sin avisar, para que no lleguen decenas de alertas de golpe.

Configuración por variables de entorno:

| Variable | Para qué |
|---|---|
| `NTFY_TOPIC` | Tema de ntfy.sh al que está suscrito el celular. Si está vacío, no se envía nada |
| `VM_TOKEN` | Token de Voice Monkey. Si está vacío, Alexa no habla |
| `VM_DEVICE` | ID del dispositivo Speaker en Voice Monkey |
| `SISMOS_DIR` | Carpeta de estado y salida (por defecto, la del script) |

Los tokens nunca se suben al repo. En el servidor van en `/etc/sismos.env` (permisos `600`):

```
NTFY_TOPIC=tu-tema
VM_TOKEN=tu-token
VM_DEVICE=tu-device-id
```

### Cron (cada minuto)

```
* * * * * flock -n /run/sismos.lock sh -c "set -a; . /etc/sismos.env; python3 /opt/sismos-panama/sismos.py" >> /var/log/sismos.log 2>&1
```

`flock -n` evita que dos revisiones se encimen si el sitio tarda en responder (el script espera hasta 30 s).

```
```

### Servir el mapa

```ini
# /etc/systemd/system/sismos-web.service
[Unit]
Description=Mapa de sismos
After=network.target
[Service]
ExecStart=/usr/bin/python3 -m http.server 8080 -d /opt/sismos-panama/web
Restart=always
DynamicUser=yes
[Install]
WantedBy=multi-user.target
```

La página se recarga sola cada minuto.

## Decisiones y límites conocidos

- **Por qué un script y no Claude:** revisar cada minuto con un agente serían 1440 ejecuciones al día; el script es gratis y corre solo.
- **Descarga con ETag:** la página pesa ~500 KB. El script guarda el `ETag` y pregunta con `If-None-Match`; si nada cambió el servidor responde 304 (0 bytes) y se usa la copia en `pagina.html`. Así revisar cada minuto casi no carga al servidor de la UP.
- **Lectura de la página:** los datos salen de los enlaces `ultimosismo.html?lt=…&ln=…&m=…`. Si la UP cambia el formato de su página, el script termina con un error y deja de avisar.
- **Sismos repetidos:** al revisar un sismo, la fuente puede mover la hora unos segundos (se observó 11:31:42 → 11:31:41). Un sismo con hora a ±90 s de uno ya visto se trata como el mismo; primero se emparejan las horas exactas y cada sismo visto se empareja con uno solo, para que dos sismos seguidos no se confundan.
- **Revisiones:** solo se avisa la primera vez que aparece un sismo (normalmente PRELIMINAR); el paso a REVISADO no avisa. `vistos.json` guarda las claves de los sismos de los últimos 30 días.
- **Magnitud mínima:** solo se avisa (celular y Alexa) desde M 5.0 (`MIN_MAG` en `sismos.py`). Los demás sismos solo salen en el mapa.
- **Tope de avisos:** como máximo 5 sismos nuevos por minuto (los más fuertes), para no agotar el límite de ntfy.sh ni que Alexa hable sin parar durante un enjambre.
- **Provincia:** casi todos los epicentros caen en el mar, así que cada sismo se asigna a la provincia de la ciudad que la fuente usa como referencia ("…de Tonosí" → Los Santos). Las ciudades que no estén en la tabla `TOWN` de `plantilla.html` salen como "Otra".
- **Límites de provincias:** son los de Natural Earth, que no separa Panamá Oeste.
- **Prioridad de los avisos:** M ≥ 5 llega con prioridad `urgent` en ntfy (suena aunque el celular esté en silencio), M ≥ 4 `high`.

## Estado

- [x] Script y mapa funcionando y probados contra el sitio real (9 oct 2026)
- [x] Voice Monkey v3 vinculado con Alexa (Speaker `sismos`); app ntfy instalada
- [x] Llave SSH de la PC al Proxmox (10 oct 2026)
- [x] Desplegado en el CT 101 `sismos` de Proxmox (Debian 13, `192.168.1.51`): cron y mapa en `http://192.168.1.51:8080`. Detalle en el repo homelab-proxmox, fase 7
- [x] Tokens en `/etc/sismos.env` del CT 101
- [x] Aviso real probado: celular (ntfy) y Alexa (Voice Monkey v3) (10 oct 2026)
- [ ] Comprobar el mapa desde fuera de casa vía Tailscale (el host ya anuncia la LAN)
- [x] Avisar también cuando un sismo pasa de preliminar a revisado (10 oct 2026)
- [x] Rutina de Alexa: cambiar la acción `open Voice Monkey` por *Skills → Voice Monkey* (con el Echo en español decía "no tengo claro cómo ayudarte con eso")
