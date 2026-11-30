# SISTEMA-DE-CONTROL-INAL-MBRICO-DE-LARGO-ALCANCE-PARA-EL-ROTOR-DE-ANTENA-RCA-VH226

Control inalámbrico del rotor de antena RCA VH226E

Este proyecto controla el rotor de antena RCA VH226E desde el celular, a cientos de metros de distancia, sin modificar la consola ni el rotor. El celular se conecta por WiFi a una Raspberry Pi Pico 2W (nodo A). El nodo A envía la orden por radio con un nRF24L01+ PA+LNA a otra Pico 2W (nodo B), y el nodo B la entrega a la consola con un LED infrarrojo, usando el mismo protocolo NEC del control remoto original.

Proyecto final de Comunicaciones Digitales, Ingeniería en Telecomunicaciones, Universidad Militar Nueva Granada (UMNG). Noviembre de 2026.

<p align="center"> <img src="imagenes/montaje_final_rotor.jpg" width="420" alt="Montaje final con el rotor"> <img src="imagenes/interfaz_web.png" width="300" alt="Página de control"> </p>
Contenido
Problema
Arquitectura
Funciones
Hardware
Conexiones
Instalación del software
Uso
Protocolos
Resultados
Estructura del repositorio
Videos
Integrantes
Problema

La consola del rotor solo recibe órdenes de su control remoto infrarrojo. Ese control necesita línea de vista y alcanza pocos metros, así que quien mide la señal tiene que ir hasta la consola en cada ajuste de la antena, y nada le confirma si la orden llegó. Este sistema permite mover la antena desde el lugar donde se mide la señal, con confirmación de cada orden.

Arquitectura
WiFi 802.11ncanal 6 · HTTP
nRF24L01+ · 2476 MHz250 kbps · EnhancedShockBurst
Infrarrojo NEC38 kHz
cable
Celular(navegador web)
Nodo APico 2W + nRF24L01+
Nodo BPico 2W + nRF24L01+
ConsolaRCA VH226E
Rotor
Enlace	Tecnología	Parámetros
Celular ↔ nodo A	WiFi IEEE 802.11n + HTTP/1.1	Red ROTOR-RCA, canal 6 (2437 MHz), IP 192.168.4.1
Nodo A ↔ nodo B	nRF24L01+ PA+LNA, Enhanced ShockBurst	Canal 76 (2476 MHz), 250 kbps, auto-ACK con 15 reintentos, CRC de 16 bits
Nodo B → consola	Infrarrojo, protocolo NEC	Portadora de 38 kHz con ciclo útil del 33 %, dirección 0x06

Diagrama de bloques del hardware

Funciones
Página web servida por el nodo A. No hay que instalar ninguna aplicación en el celular.
Todas las teclas de la consola: CW, CCW, INITIAL, MEMORY y las posiciones A a J, U y L.
Giro por tiempo: se elige una duración de hasta 30 s.
Giro sostenido: el rotor gira mientras se mantiene presionado el botón y se detiene al soltarlo.
Confirmación en dos niveles: el ACK por hardware del radio y una respuesta A|seq|OK del nodo B, con 3 reintentos.
Parada automática: el giro se detiene si pasa 1 s sin señal y nunca dura más de 60 s.
Estado del enlace en la página: nodo B en línea, latidos perdidos y reintentos del radio.
Hardware
Cantidad	Componente	Uso
2	Raspberry Pi Pico 2W (RP2350 + CYW43439)	Nodo A y nodo B
2	Transceptor nRF24L01+ PA+LNA con antena SMA de 2 dBi	Radioenlace entre los nodos
1	LED infrarrojo	Emisor hacia la consola (nodo B)
1	Resistencia de 150 Ω	Limita la corriente del LED (unos 12 mA)
1	Rotor de antena RCA VH226E con consola	Equipo que se controla
2	Cajas, cargadores USB de 5 V y cables	Montaje final
<p align="center"> <img src="imagenes/nodos_exterior.jpg" width="600" alt="Nodo A y caja del nodo B"> </p>
Conexiones

El cableado SPI es el mismo en los dos nodos:

nRF24L01+	Pico 2W	Pin físico
VCC	3V3(OUT)	36
GND	GND	38
MISO	GP16 (SPI0 RX)	21
SCK	GP18 (SPI0 SCK)	24
MOSI	GP19 (SPI0 TX)	25
CSN	GP20	26
CE	GP17	22

LED infrarrojo (solo en el nodo B): GP15 (pin 20) → resistencia de 150 Ω → LED → GND (pin 18).

⚠️ El nRF24L01+ funciona solo con 3,3 V. No lo conecte a 5 V.

Los esquemáticos en KiCad 7 están en esquematicos/.

Nodo A	Nodo B
Esquemático nodo A	Esquemático nodo B
Instalación del software
Instale el firmware de MicroPython para Raspberry Pi Pico 2W. Mantenga presionado BOOTSEL, conecte la placa por USB y copie el archivo .uf2 en la unidad RP2350.
Abra Thonny y elija el intérprete MicroPython (Raspberry Pi Pico).
Guarde los archivos en la placa con Archivo → Guardar como → Raspberry Pi Pico:
Placa	Archivos
Nodo A	nodo_a/main.py, nodo_a/index.html, nodo_a/nrf24.py
Nodo B	nodo_b/main.py, nodo_b/nrf24.py
Desconecte la placa del computador y aliméntela con su cargador. Si el programa se ejecuta desde Thonny sin guardarlo como main.py en la placa, se detiene al cerrar Thonny.
Parámetros que se pueden cambiar (al inicio de cada main.py)
Parámetro	Valor	Nodo	Nota
SSID / PASSWORD	ROTOR-RCA / 12345678	A	Se recomienda cambiar la contraseña
CHANNEL	6	A	Canal WiFi
CANAL_NRF	76	A y B	Debe ser igual en los dos nodos
VELOCIDAD_NRF	250 kbps	A y B	Menor velocidad = mayor alcance
MIN_EMISION_S	0.25 s	B	Tiempo mínimo de repeticiones NEC por orden
Uso
Encienda el nodo B. El LED de la placa parpadea mientras busca al nodo A.
Encienda el nodo A. Cuando los nodos se encuentran, el LED del nodo A se enciende y el del nodo B queda fijo.
Conecte el celular a la red ROTOR-RCA (contraseña 12345678). El celular dirá "sin Internet"; es normal.
Abra http://192.168.4.1 en el navegador. Si no carga, apague los datos móviles.
Verifique que aparezca "Nodo B en línea" y use los botones.
LED	Estado	Significado
Nodo A	Encendido / apagado	Nodo B en línea / sin latido por 5 s
Nodo B	Fijo	Enlace con el nodo A activo
Nodo B	Parpadeo lento	Buscando al nodo A
Nodo B	Parpadeo rápido	El nRF24L01+ no responde (revisar el cableado)
Protocolos
Mensajes entre los nodos (texto, máximo 32 bytes)
Dirección	Mensaje	Significado
A → B	C|seq|CMD|seg	Orden (por ejemplo C|214|PRESET_A|0.0)
A → B	M|seq|CMD / S|seq / P|seq	Inicio, continuación (cada 250 ms) y fin del giro sostenido
B → A	H|n|reint	Latido cada 1 s
B → A	A|seq|OK	Confirmación de la orden
B → A	F|seq|reps	Fin de la emisión infrarroja
Códigos NEC de la consola (dirección 0x06, complemento 0xF9)
Tecla	Código	Tecla	Código
CW	0x11EE	INITIAL	0x10EF
CCW	0x12ED	MEMORY	0x13EC
A … L (12 teclas)	0x04FB … 0x0FF0		

Los códigos se obtuvieron leyendo el control original con un lector infrarrojo FNIRSI LCR-P1.

Trama NEC

Resultados
Medición	Resultado
Bus SPI (analizador lógico, 12 MS/s)	2 MHz, modo 0; 69 envíos sin reintentos; 2,17 ms hasta el ACK del radio
Órdenes desde la página	16 de 16 confirmadas; mediana de 9,4 ms hasta la confirmación
Señal del LED infrarrojo	Portadora de 38 kHz con ciclo útil del 33 %; tramas NEC decodificadas correctamente
WiFi del nodo A (Anritsu MS2724B y WiFi Analyzer)	Canal 6, 2437 MHz, 20 MHz de ancho, −42 dBm a 1 m
Presupuesto de enlace del nRF24L01+	128 dB de pérdida máxima admisible; 24,2 km en espacio libre (teórico)
Prueba de alcance	Enlace funcionando a unos 241 m con los equipos a ras de suelo

Las capturas originales del analizador lógico (.sal), los datos del analizador de espectro (.csv) y los scripts de procesamiento están en mediciones/.

Bus SPI del nodo A	Espectrograma del canal 6
SPI	Espectro
Estructura del repositorio
├── README.md
├── nodo_a/              Programa del nodo A (main.py, index.html, nrf24.py)
├── nodo_b/              Programa del nodo B (main.py, nrf24.py)
├── esquematicos/        Proyecto KiCad 7 de los dos nodos y PDF
├── mediciones/          Archivos fuente de las mediciones y scripts en Python
├── imagenes/            Figuras usadas en este README
└── documentos/          Informe final y presentación
Videos
Montaje y funcionamiento en el laboratorio
Prueba de alcance
Prueba de alcance: orden desde el punto más lejano
Integrantes
Integrante	Código	Rol
William Enrique Galvis Correa	1401560	Nodo A, punto de acceso WiFi, aplicación web y mediciones de espectro
Paula Valentina Quintero Rincón	1401584	Radioenlace nRF24L01+, protocolo entre nodos y prueba de alcance
Ediem Andrey Valero Sarmiento	1401608	Hardware, etapa infrarroja del nodo B y esquemáticos

Docente: José Rugeles · Comunicaciones Digitales · Universidad Militar Nueva Granada
