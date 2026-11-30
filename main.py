# ============================================================
# NODO A - PAGINA WEB + nRF24L01  (el que queda junto al usuario)
# Raspberry Pi Pico 2W - MicroPython
# Copiar a la raiz del Pico A: main.py, index.html y nrf24.py
#
# Que hace:
#   1. Crea un punto de acceso WiFi (SOLO para el celular).
#   2. Sirve la pagina de control en http://192.168.4.1
#   3. Reenvia cada orden al nodo B por nRF24L01 y espera su confirmacion.
#
# CONEXION nRF24L01 -> Pico A (igual en el Pico B)
#   VCC  -> 3V3(OUT)  pin 36   (NUNCA a 5 V; condensador 10-100 uF VCC-GND)
#   GND  -> GND       pin 38
#   SCK  -> GP18      pin 24
#   MOSI -> GP19      pin 25
#   MISO -> GP16      pin 21
#   CSN  -> GP17      pin 22
#   CE   -> GP14      pin 19
#
# PROTOCOLO A-B (texto, maximo 32 bytes = un paquete del nRF24L01)
#   B -> A   H|n|reint      latido cada 1 s (n = contador, reint = reintentos
#                           del latido anterior)
#   A -> B   C|seq|CMD|seg  orden (seq 1..255, seg con un decimal)
#   B -> A   A|seq|OK       confirmacion de recepcion (o A|seq|ERR)
#   B -> A   F|seq|reps     fin de la emision IR (reps = repeticiones NEC)
# ============================================================
import network
import socket
import select
import time
import json
import gc
from machine import Pin, SPI
from nrf24 import NRF24

# ---------------- CONFIGURACION WiFi (celular <-> Pico A) ----------------
SSID = 'ROTOR-RCA'
PASSWORD = '12345678'         # minimo 8 caracteres
CHANNEL = 6                   # WiFi canal 6 = 2426-2448 MHz
IP = '192.168.4.1'
MASK = '255.255.255.0'
HTML_FILE = 'index.html'
HTTP_PORT = 80
REQUEST_TIMEOUT_MS = 3000
MAX_HEADER_BYTES = 4096

# ---------------- CONFIGURACION nRF24L01 (Pico A <-> Pico B) ----------------
# Debe ser IDENTICA en el Pico B (con las direcciones cruzadas).
CANAL_NRF = 76                # 2476 MHz: lejos del WiFi canal 6. No pasar de 83.
VELOCIDAD_NRF = 250           # kbps: la de mayor alcance
POTENCIA_NRF = 0              # dBm: la maxima
DIR_A = b'RCA-A'              # donde escucha el Pico A
DIR_B = b'RCA-B'              # donde escucha el Pico B
PIN_SCK, PIN_MOSI, PIN_MISO, PIN_CSN, PIN_CE = 18, 19, 16, 20, 17

ACK_TIMEOUT_MS = 300          # espera de confirmacion por intento
REINTENTOS = 3
HB_VIGENCIA_MS = 5000         # B "en linea" si envio latido hace menos de esto
MAX_SEGUNDOS = 30             # duracion maxima de un giro
MARGEN_FIN_MS = 3000          # holgura para recibir el aviso de fin de B
MAX_REGISTRO = 8
VENTANA_LATIDOS = 30          # latidos usados para las estadisticas

COMANDOS = ('INITIAL', 'CW', 'CCW', 'MEMORY',
            'PRESET_A', 'PRESET_B', 'PRESET_C', 'PRESET_D',
            'PRESET_E', 'PRESET_F', 'PRESET_G', 'PRESET_H',
            'PRESET_I', 'PRESET_J', 'PRESET_U', 'PRESET_L')


# ============================================================
# 1. CAPA DE ENLACE A-B POR nRF24L01
# ============================================================

class EnlaceNRF:

    def __init__(self):
        spi = SPI(0, baudrate=2000000, polarity=0, phase=0,
                  sck=Pin(PIN_SCK), mosi=Pin(PIN_MOSI), miso=Pin(PIN_MISO))
        # ARD distinto en A y B: si los dos transmiten a la vez, sus
        # reintentos no vuelven a chocar.
        self.radio = NRF24(spi, Pin(PIN_CSN), Pin(PIN_CE), canal=CANAL_NRF,
                           velocidad=VELOCIDAD_NRF, potencia=POTENCIA_NRF,
                           ard_us=1500)
        self.radio.direcciones(DIR_A, DIR_B)
        self.radio.escuchar()
        self.NOMBRE = 'nRF24L01 canal {} ({} MHz), {} kbps'.format(
            CANAL_NRF, 2400 + CANAL_NRF, VELOCIDAD_NRF)

    def enviar(self, texto):
        """True si B confirmo el paquete por hardware."""
        return self.radio.enviar(texto.encode())

    def recibir(self):
        """Devuelve el texto recibido o None si no hay nada pendiente."""
        datos = self.radio.recibir()
        if datos is None:
            return None
        try:
            return datos.decode()
        except UnicodeError:
            return None

    def cerrar(self):
        self.radio.apagar()


# ============================================================
# 2. ESTADO DEL NODO B Y ENVIO DE ORDENES
# ============================================================

class Controlador:

    def __init__(self, enlace):
        self.enlace = enlace
        # Arranca en un valor variable para que, si A se reinicia, B no tome
        # la primera orden como un duplicado de la ultima que recibio.
        self.seq = time.ticks_ms() % 255
        self.ultimo_hb = None
        self.latidos = []         # contadores de los ultimos latidos de B
        self.reint_b = []         # reintentos que B necesito en cada latido
        self.rpd = None           # 1 = ultimo paquete de B llego > -64 dBm
        self.esperando = 0        # seq cuya confirmacion se espera
        self.ack = None
        self.ocupado_seq = 0      # orden que B esta ejecutando
        self.ocupado_hasta = 0
        self.terminado = 0        # ultima seq que B reporto como terminada
        self.sin_confirmar = 0    # orden que A dio por fallida (por si B si la ejecuto)
        self.registro = []

    # ---- estado ----
    def ocupado(self):
        return bool(self.ocupado_seq) and time.ticks_diff(self.ocupado_hasta, time.ticks_ms()) > 0

    def en_linea(self):
        # Mientras B emite el IR no envia latidos, por eso "ocupado" cuenta como en linea.
        if self.ocupado():
            return True
        return (self.ultimo_hb is not None and
                time.ticks_diff(time.ticks_ms(), self.ultimo_hb) < HB_VIGENCIA_MS)

    def agregar(self, texto):
        print(texto)
        self.registro.insert(0, texto)
        del self.registro[MAX_REGISTRO:]

    def perdidas(self):
        """% de latidos que B envio y no llegaron (por saltos en el contador)."""
        if len(self.latidos) < 2:
            return None
        esperados = self.latidos[-1] - self.latidos[0] + 1
        return round(100 * (esperados - len(self.latidos)) / esperados)

    def estado(self):
        latido = None
        if self.ultimo_hb is not None:
            latido = time.ticks_diff(time.ticks_ms(), self.ultimo_hb)
        reint = None
        if self.reint_b:
            reint = round(sum(self.reint_b) / len(self.reint_b), 1)
        return {
            'b': self.en_linea(),
            'latido_ms': latido,
            'ocupado': self.ocupado(),
            'enlace': self.enlace.NOMBRE,
            'rpd': self.rpd,
            'perdidas': self.perdidas(),
            'reintentos': reint,
            'registro': self.registro,
        }

    # ---- mensajes que llegan de B ----
    def atender_enlace(self):
        while True:
            texto = self.enlace.recibir()
            if texto is None:
                return
            self.rpd = self.enlace.radio.rpd
            try:
                self.procesar(texto)
            except (ValueError, IndexError):
                print('Mensaje mal formado:', texto)

    def procesar(self, texto):
        campos = texto.split('|')
        tipo = campos[0]
        if tipo == 'H':
            nuevo = not self.en_linea()
            self.ultimo_hb = time.ticks_ms()
            n = int(campos[1])
            if self.latidos and n <= self.latidos[-1]:
                self.latidos = []             # B se reinicio: estadisticas nuevas
                self.reint_b = []
            self.latidos.append(n)
            del self.latidos[:-VENTANA_LATIDOS]
            if len(campos) >= 3 and len(self.latidos) > 1:
                self.reint_b.append(int(campos[2]))
                del self.reint_b[:-VENTANA_LATIDOS]
            if nuevo:
                self.agregar('Nodo B en linea por nRF24L01')
        elif tipo == 'A':
            self.ultimo_hb = time.ticks_ms()
            if int(campos[1]) == self.esperando:
                self.ack = campos[2:]
        elif tipo == 'F':
            self.ultimo_hb = time.ticks_ms()
            seq = int(campos[1])
            self.terminado = seq
            if seq == self.ocupado_seq:
                self.ocupado_seq = 0
            if seq == self.sin_confirmar:
                self.sin_confirmar = 0
                self.agregar('#{} SI se ejecuto: solo se perdio la confirmacion '
                             '({} repeticiones)'.format(seq, campos[2]))
            else:
                self.agregar('#{} terminado ({} repeticiones)'.format(seq, campos[2]))
        else:
            print('Mensaje desconocido:', texto)

    # ---- orden desde la pagina web ----
    def enviar_comando(self, comando, segundos):
        if comando not in COMANDOS:
            return 400, {'ok': False, 'msg': 'Comando no valido: ' + comando}
        if not 0 <= segundos <= MAX_SEGUNDOS:
            return 400, {'ok': False, 'msg': 'Duracion fuera de rango (0 a {} s)'.format(MAX_SEGUNDOS)}
        if not self.en_linea():
            return 503, {'ok': False, 'msg': 'Nodo B fuera de linea'}
        if self.ocupado():
            return 409, {'ok': False, 'msg': 'Nodo B ocupado con la orden anterior'}

        self.seq = self.seq % 255 + 1
        seq = self.seq
        mensaje = 'C|{}|{}|{:.1f}'.format(seq, comando, segundos)
        descripcion = '#{} {}'.format(seq, comando)
        if segundos:
            descripcion += ' {:.1f} s'.format(segundos)

        self.esperando = seq
        self.ack = None
        inicio = time.ticks_ms()
        intento = 0
        while intento < REINTENTOS and self.ack is None:
            intento += 1
            if not self.enlace.enviar(mensaje):
                # El modulo de B no confirmo el paquete: se intenta de nuevo.
                self.atender_enlace()
                time.sleep_ms(30)
                continue
            t0 = time.ticks_ms()
            while time.ticks_diff(time.ticks_ms(), t0) < ACK_TIMEOUT_MS:
                self.atender_enlace()
                if self.ack is not None:
                    break
                time.sleep_ms(2)
        self.esperando = 0
        tiempo = time.ticks_diff(time.ticks_ms(), inicio)

        if self.ack is None:
            # B pudo recibirla y estar ocupado emitiendo el IR: si luego llega su
            # aviso de fin, el registro lo aclara. B nunca la ejecuta dos veces.
            self.sin_confirmar = seq
            self.agregar(descripcion + ': sin confirmacion')
            return 504, {'ok': False, 'msg': 'B no confirmo tras {} intentos. Si el rotor '
                         'se movio, la orden si llego (vea el registro).'.format(REINTENTOS)}
        if self.ack[0] != 'OK':
            self.agregar(descripcion + ': rechazada por B')
            return 502, {'ok': False, 'msg': 'B rechazo la orden'}

        # Si el aviso de fin ya llego junto con la confirmacion, B no queda ocupado.
        if self.terminado != seq:
            self.ocupado_seq = seq
            self.ocupado_hasta = time.ticks_add(time.ticks_ms(),
                                                int(segundos * 1000) + MARGEN_FIN_MS)
        texto = '{}: confirmada en {} ms, {} intento{}'.format(
            descripcion, tiempo, intento, '' if intento == 1 else 's')
        self.agregar(texto)
        return 200, {'ok': True, 'msg': texto, 'tiempo_ms': tiempo, 'intentos': intento}


# ============================================================
# 3. SERVIDOR HTTP
# ============================================================

ESTADOS_HTTP = {200: '200 OK', 204: '204 No Content', 400: '400 Bad Request',
                404: '404 Not Found', 405: '405 Method Not Allowed',
                408: '408 Request Timeout', 409: '409 Conflict',
                502: '502 Bad Gateway', 503: '503 Service Unavailable',
                504: '504 Gateway Timeout'}


class HTTPError(Exception):
    def __init__(self, codigo, mensaje):
        self.codigo = codigo
        self.mensaje = mensaje


def send_response(conn, codigo=200, content_type='text/plain; charset=utf-8',
                  body=b'', head_only=False):
    if isinstance(body, str):
        body = body.encode('utf-8')
    header = 'HTTP/1.1 {}\r\nContent-Type: {}\r\n'.format(ESTADOS_HTTP[codigo], content_type)
    if codigo != 204:
        header += 'Content-Length: {}\r\n'.format(len(body))
    header += 'Connection: close\r\nCache-Control: no-store\r\n\r\n'
    conn.sendall(header.encode('utf-8'))
    if body and not head_only:
        conn.sendall(body)


def send_json(conn, codigo, objeto):
    send_response(conn, codigo, 'application/json', json.dumps(objeto))


def read_request(conn):
    data = b''
    started = time.ticks_ms()
    while b'\r\n\r\n' not in data:
        remaining = REQUEST_TIMEOUT_MS - time.ticks_diff(time.ticks_ms(), started)
        if remaining <= 0:
            raise HTTPError(408, 'Tiempo de espera agotado')
        if len(data) >= MAX_HEADER_BYTES:
            raise HTTPError(400, 'Cabeceras demasiado grandes')
        conn.settimeout(remaining / 1000)
        try:
            chunk = conn.recv(min(512, MAX_HEADER_BYTES - len(data)))
        except OSError:
            raise HTTPError(408, 'No se completo la peticion')
        if not chunk:
            raise HTTPError(400, 'Peticion incompleta')
        data += chunk
    try:
        linea = data.split(b'\r\n', 1)[0].decode('utf-8')
        method, target, version = linea.split()
        if version not in ('HTTP/1.0', 'HTTP/1.1') or not target.startswith('/'):
            raise ValueError
    except (ValueError, UnicodeError):
        raise HTTPError(400, 'Formato de peticion invalido')
    path, _, query = target.partition('?')
    return method, path, parse_query(query)


def parse_query(query):
    # Los parametros son nombres de comando y numeros: no hace falta decodificar %XX.
    params = {}
    for par in query.split('&'):
        if '=' in par:
            clave, valor = par.split('=', 1)
            params[clave] = valor
    return params


def handle_request(conn, method, path, params, ctrl, index_bytes):
    if path == '/cmd':
        if method != 'POST':
            send_response(conn, 405, body='Use POST')
            return
        comando = params.get('c', '').upper()
        try:
            segundos = float(params.get('s', '0'))
        except ValueError:
            send_json(conn, 400, {'ok': False, 'msg': 'Duracion no numerica'})
            return
        codigo, respuesta = ctrl.enviar_comando(comando, segundos)
        send_json(conn, codigo, respuesta)
    elif path == '/estado':
        send_json(conn, 200, ctrl.estado())
    elif path == '/favicon.ico':
        send_response(conn, 204)
    elif path in ('/', '/index.html'):
        if method not in ('GET', 'HEAD'):
            send_response(conn, 405, body='Use GET')
        elif index_bytes is None:
            send_response(conn, 503, body='Falta index.html. Copielo a la raiz y reinicie.')
        else:
            send_response(conn, 200, 'text/html; charset=utf-8', index_bytes,
                          head_only=method == 'HEAD')
    else:
        send_response(conn, 404, body='Ruta no encontrada')


# ============================================================
# 4. PUNTO DE ACCESO Y PROGRAMA PRINCIPAL
# ============================================================

def start_ap(ap):
    ap.active(False)
    time.sleep_ms(100)
    try:
        ap.config(ssid=SSID, password=PASSWORD, channel=CHANNEL)
    except TypeError:
        ap.config(essid=SSID, password=PASSWORD, channel=CHANNEL)
    ap.ifconfig((IP, MASK, IP, IP))
    ap.active(True)
    started = time.ticks_ms()
    while not ap.active():
        if time.ticks_diff(time.ticks_ms(), started) >= 10000:
            raise RuntimeError('El AP no se activo a tiempo')
        time.sleep_ms(50)
    print('AP:', SSID, '| IP:', ap.ifconfig()[0], '| Canal WiFi:', CHANNEL)
    print('Abrir http://{}/ desde el celular conectado a esta red'.format(IP))


def main():
    led = Pin('LED', Pin.OUT)       # encendido = nodo B en linea
    led.value(0)
    ap = network.WLAN(network.AP_IF)
    srv = None
    enlace = None
    try:
        enlace = EnlaceNRF()
        print('nRF24L01 listo:', enlace.NOMBRE)
        ctrl = Controlador(enlace)

        start_ap(ap)
        try:
            with open(HTML_FILE, 'rb') as archivo:
                index_bytes = archivo.read()
        except OSError as error:
            print('No se pudo cargar index.html:', error)
            index_bytes = None

        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('0.0.0.0', HTTP_PORT))
        srv.listen(3)
        poller = select.poll()
        poller.register(srv, select.POLLIN)
        print('Servidor listo. Esperando al nodo B... Ctrl+C para detener.')

        while True:
            ctrl.atender_enlace()
            led.value(1 if ctrl.en_linea() else 0)
            if not poller.poll(50):
                continue
            conn, remote = srv.accept()
            try:
                method, path, params = read_request(conn)
                conn.settimeout(REQUEST_TIMEOUT_MS / 1000)
                handle_request(conn, method, path, params, ctrl, index_bytes)
            except HTTPError as error:
                print(remote, error.codigo, error.mensaje)
                try:
                    conn.settimeout(1)
                    send_response(conn, error.codigo, body=error.mensaje)
                except OSError:
                    pass
            except Exception as error:
                print('Error atendiendo a', remote, ':', error)
            finally:
                conn.close()
                gc.collect()
    except KeyboardInterrupt:
        print('\nServidor detenido.')
    except OSError as error:
        # Normalmente: nRF24L01 mal conectado. El LED parpadea rapido.
        print('ERROR:', error)
        for _ in range(40):
            led.toggle()
            time.sleep_ms(100)
    finally:
        if srv is not None:
            srv.close()
        if enlace is not None:
            enlace.cerrar()
        led.value(0)
        ap.active(False)


if __name__ == '__main__':
    main()
