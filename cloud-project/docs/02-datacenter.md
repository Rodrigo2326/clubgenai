# Módulo 5 — Diseño del data center y comparativa física vs nube

Caso: **CAJA MUNICIPAL ICA**

> **Aviso.** Todas las cifras de este documento son **supuestos del equipo**
> para un ejercicio académico. Los precios de hardware son órdenes de magnitud
> de catálogo, no cotizaciones; la tarifa eléctrica es referencial. No son
> datos de ninguna entidad real. Los supuestos están marcados como editables
> para que puedan ajustarse.

---

## 1. El escenario

La pregunta que responde este módulo: **¿cuánto costaría a la caja alojar QAI
en su propia sala de cómputo, en lugar de en la nube?**

La diferencia decisiva frente al AS-IS actual es que, sin AWS, **no hay
Bedrock**. La caja tendría que ejecutar los modelos de lenguaje por su cuenta,
lo que obliga a comprar servidores con GPU. Esa partida domina todo el
presupuesto y es la que cambia la conversación.

### Supuestos de carga (editables)

| Parámetro | Valor | Nota |
|---|---|---|
| Usuarios con acceso | 450 | |
| Consultas por día hábil | 1 800 | |
| Pico de consultas por minuto | 25 | 10:00–12:00 |
| Consultas que invocan el modelo | 66 % | el resto se sirve de caché |
| Tokens por consulta (entrada + salida) | ~2 900 | medido en el dataset sintético |
| Documentos normativos | 340 | |
| Retención de logs de auditoría | 5 años | exigencia regulatoria |
| Crecimiento anual previsto | 25 % | |

---

## 2. Cómputo

### 2.1 Servidores de aplicación

Sustituyen a los nodos del clúster Kubernetes.

| Elemento | Cantidad | Especificación | Potencia unitaria |
|---|---|---|---|
| Servidor de aplicación | 3 | 2× Xeon Silver (32 vCPU), 128 GB RAM | 450 W |

Tres y no dos: con dos, perder uno durante una ventana de mantenimiento
dejaría el servicio sin redundancia. Es el mismo criterio que las 3 réplicas
del Deployment.

**Subtotal: 1 350 W**

### 2.2 Servidores de inferencia (GPU)

Esta es la partida que define el proyecto.

Para servir un modelo equivalente a los que usa la plataforma con latencia
aceptable, se necesita memoria de GPU suficiente para alojar el modelo
cuantizado más el contexto de las sesiones concurrentes.

| Elemento | Cantidad | Especificación | Potencia unitaria |
|---|---|---|---|
| Servidor GPU | 2 | 2× NVIDIA L40S 48 GB, 1× Xeon Gold, 256 GB RAM | 1 600 W |

Dos servidores: uno no da redundancia, y durante el pico de la mañana un solo
equipo no sostiene 25 consultas por minuto con respuestas de ~500 tokens.

**Subtotal: 3 200 W**

> Es el 60 % de la potencia total y aproximadamente el 55 % del CAPEX. En la
> nube esta partida sencillamente no existe: Bedrock se paga por token
> consumido.

### 2.3 Base de datos y base vectorial

| Elemento | Cantidad | Especificación | Potencia unitaria |
|---|---|---|---|
| Servidor de base de datos | 2 | 16 vCPU, 64 GB RAM, SSD NVMe, en alta disponibilidad | 400 W |
| Servidor de base vectorial | 1 | 16 vCPU, 64 GB RAM, SSD NVMe | 400 W |

**Subtotal: 1 200 W**

### 2.4 Resumen de cómputo

| Categoría | Equipos | Potencia |
|---|---|---|
| Aplicación | 3 | 1 350 W |
| GPU (inferencia) | 2 | 3 200 W |
| Base de datos | 2 | 800 W |
| Base vectorial | 1 | 400 W |
| **Total** | **8** | **5 750 W** |

---

## 3. Almacenamiento

| Concepto | Cálculo | Capacidad útil |
|---|---|---|
| Documentos normativos | 340 documentos × ~8 MB | 3 GB |
| Índice vectorial | ~5× el tamaño del corpus | 15 GB |
| Base de datos transaccional | Usuarios, sesiones, configuración | 50 GB |
| **Logs de auditoría (5 años)** | 1 800/día × 365 × 5 × 2 KB | **6,6 TB** |
| Copias de seguridad | 2× los datos vivos | 14 TB |
| Sistema operativo e imágenes | 8 servidores × 500 GB | 4 TB |

**Capacidad útil necesaria: ~25 TB**

Con RAID 6 (dos discos de paridad) y un 30 % de holgura para crecimiento:

| Elemento | Cantidad | Especificación | Potencia |
|---|---|---|---|
| Cabina de almacenamiento | 1 | 24 bahías, 12× 4 TB SAS en RAID 6 (40 TB brutos, ~32 TB útiles) | 600 W |
| Unidad de cinta para respaldo | 1 | LTO-8, respaldo fuera de línea | 100 W |

**Subtotal: 700 W**

El dato llamativo: **los logs de auditoría son el 26 % del almacenamiento
útil**. Es exactamente el problema que el módulo 3 resuelve con Spark.

---

## 4. Red

| Elemento | Cantidad | Especificación | Potencia unitaria |
|---|---|---|---|
| Switch de core | 2 | 24 puertos 10 GbE, apilados | 150 W |
| Switch de acceso | 2 | 48 puertos 1 GbE | 100 W |
| Cortafuegos | 2 | Siguiente generación, en alta disponibilidad | 200 W |
| Enlace a Internet | 2 | 500 Mbps de dos operadores distintos | — |

Todo duplicado: un switch de core sin pareja sería un punto único de falla tan
grave como el servidor actual.

**Subtotal: 900 W**

---

## 5. Energía

### 5.1 Potencia de TI

| Categoría | Potencia |
|---|---|
| Cómputo | 5 750 W |
| Almacenamiento | 700 W |
| Red | 900 W |
| **Potencia de TI total** | **7 350 W** |

### 5.2 Sistema de alimentación ininterrumpida

Fórmula del enunciado: **kVA = (W / 0,9) × 1,25**

```
kVA = (7 350 / 0,9) × 1,25 = 8 167 × 1,25 = 10,2 kVA
```

| Elemento | Especificación |
|---|---|
| UPS | **12 kVA** en línea de doble conversión (valor comercial inmediato superior) |
| Autonomía | 15 minutos a plena carga: suficiente para arrancar el generador o apagar de forma ordenada |
| Configuración | N+1: dos unidades de 12 kVA |

### 5.3 Grupo electrógeno

| Elemento | Especificación |
|---|---|
| Generador | 25 kVA diésel |
| Por qué 25 y no 12 | Debe alimentar también la climatización, que es la mayor carga no-TI |
| Autonomía | 8 horas con el depósito lleno |

---

## 6. Climatización

Fórmulas del enunciado:

```
BTU/h  = W × 3,412 = 7 350 × 3,412 = 25 078 BTU/h
Toneladas = BTU/h ÷ 12 000 = 25 078 ÷ 12 000 = 2,1 toneladas de refrigeración
```

Con redundancia N+1 y holgura para el crecimiento previsto:

| Elemento | Cantidad | Capacidad |
|---|---|---|
| Unidad de precisión | 2 | 3 toneladas cada una (una de respaldo) |

### Consumo con PUE

Con el **PUE de 1,6** que indica el enunciado:

```
Potencia total de la instalacion = 7 350 W × 1,6 = 11 760 W
Consumo no-TI (clima, UPS, iluminacion) = 4 410 W
```

Es decir: por cada vatio que consume el equipamiento informático, se consumen
0,6 adicionales en enfriarlo y alimentarlo. Un data center de hiperescala opera
en torno a 1,1.

---

## 7. Tier y racks

| Aspecto | Decisión |
|---|---|
| **Tier objetivo** | **Tier II** (componentes redundantes, una sola vía de distribución) |
| Disponibilidad esperada | 99,741 % — unas 22 horas de parada al año |
| Por qué no Tier III | Exigiría vías de distribución eléctrica y de refrigeración duplicadas y mantenimiento concurrente. El sobrecoste no se justifica para un asistente de consulta interna que no interrumpe la operación de caja. |
| Racks | 2 racks de 42U: uno de cómputo y GPU, otro de almacenamiento y red |

---

## 8. Coste total de propiedad a 3 años

### 8.1 CAPEX (inversión inicial)

| Partida | Cantidad | Unitario (USD) | Total (USD) |
|---|---|---|---|
| Servidores de aplicación | 3 | 9 000 | 27 000 |
| **Servidores GPU** | 2 | **42 000** | **84 000** |
| Servidores de base de datos | 2 | 11 000 | 22 000 |
| Servidor de base vectorial | 1 | 11 000 | 11 000 |
| Cabina de almacenamiento (40 TB) | 1 | 28 000 | 28 000 |
| Unidad de cinta LTO-8 | 1 | 6 000 | 6 000 |
| Switches de core | 2 | 7 000 | 14 000 |
| Switches de acceso | 2 | 2 500 | 5 000 |
| Cortafuegos | 2 | 9 000 | 18 000 |
| UPS 12 kVA | 2 | 9 500 | 19 000 |
| Generador 25 kVA | 1 | 17 000 | 17 000 |
| Climatización de precisión | 2 | 13 000 | 26 000 |
| Racks, PDU y cableado | 2 | 4 500 | 9 000 |
| Obra civil y acondicionamiento | 1 | 25 000 | 25 000 |
| Licencias de software base | — | 18 000 | 18 000 |
| **CAPEX TOTAL** | | | **329 000** |

### 8.2 OPEX anual

**Energía**

```
Consumo = 11 760 W × 24 h × 365 dias = 103 018 kWh/ano
Tarifa referencial en Peru (media tension) = 0,16 USD/kWh
Costo anual = 103 018 × 0,16 = 16 483 USD
```

| Partida | Anual (USD) | Nota |
|---|---|---|
| Energía eléctrica | 16 483 | Calculado arriba |
| Enlaces a Internet | 9 600 | 2 × 400 USD/mes |
| Mantenimiento de hardware | 26 320 | 8 % del CAPEX de equipamiento |
| Personal de operación | 54 000 | 1,5 personas dedicadas |
| Licencias y soporte | 12 000 | |
| Seguros y contingencias | 6 500 | |
| **OPEX ANUAL** | **124 903** | |

### 8.3 TCO a 3 años — on-premise

| Concepto | USD |
|---|---|
| CAPEX | 329 000 |
| OPEX × 3 años | 374 709 |
| **TOTAL 3 AÑOS** | **703 709** |
| **Promedio mensual** | **19 547** |

---

## 9. El mismo servicio en la nube

Dimensionado para la carga real de la caja (no para el piloto de demostración,
que cuesta céntimos).

| Servicio | Configuración | Mensual (USD) |
|---|---|---|
| EKS o k3s sobre EC2 | 3 × m6i.xlarge reservadas a 3 años | 320 |
| **Bedrock (inferencia)** | 1 800 consultas/día × 66 % × 2 900 tokens | **310** |
| RDS PostgreSQL | db.m6g.large Multi-AZ, 200 GB | 285 |
| DynamoDB | Pago por solicitud | 45 |
| S3 | 8 TB con transición a clases frías | 140 |
| Bedrock Knowledge Base (S3 Vectors) | 340 documentos indexados | 25 |
| Balanceador y transferencia | | 65 |
| Copias de seguridad | | 90 |
| CloudWatch y observabilidad | | 70 |
| Soporte AWS (Business) | | 180 |
| **TOTAL MENSUAL** | | **1 530** |

### TCO a 3 años — nube

| Concepto | USD |
|---|---|
| 1 530 × 36 meses | 55 080 |
| Migración e implantación (una vez) | 18 000 |
| **TOTAL 3 AÑOS** | **73 080** |
| **Promedio mensual** | **2 030** |

---

## 10. Comparativa

| | On-premise | Nube | Diferencia |
|---|---|---|---|
| Inversión inicial | 329 000 USD | 18 000 USD | **−94 %** |
| Costo mensual promedio | 19 547 USD | 2 030 USD | **−90 %** |
| **TCO a 3 años** | **703 709 USD** | **73 080 USD** | **−90 %** |

El factor dominante es la **inferencia**. Los dos servidores GPU cuestan
84 000 USD de entrada más su energía y mantenimiento, para atender 1 800
consultas diarias. Bedrock cobra 310 USD al mes por la misma carga.

El punto de equilibrio aparecería con un volumen de consultas entre 15 y 20
veces mayor al actual, momento en el que las GPU propias empezarían a
amortizarse. Para la caja, con 450 usuarios internos, ese escenario no es
previsible.

### Matriz comparativa

| Criterio | On-premise | Nube | Comentario |
|---|---|---|---|
| **Costo** | ✗ Muy alto | ✓ 90 % menor | Dominado por las GPU |
| **Escalabilidad** | ✗ Comprar hardware: 8-12 semanas | ✓ Minutos | El HPA escala solo |
| **Disponibilidad** | ~ Tier II: 99,74 % | ✓ 99,95 % en Multi-AZ | 22 h/año frente a 4 h/año |
| **Aprovisionamiento** | ✗ Semanas | ✓ Minutos | Terraform lo crea en una orden |
| **Seguridad** | ~ Control total, responsabilidad total | ~ Responsabilidad compartida | La nube trae cifrado y auditoría de serie; la configuración sigue siendo responsabilidad propia |
| **Control** | ✓ Total sobre el hardware y los datos | ~ Limitado por el proveedor | Único criterio donde on-premise gana claramente |
| **Dependencia del proveedor** | ✓ Ninguna | ✗ Alta | Mitigable con contenedores y Terraform |
| **Cumplimiento regulatorio** | ~ Datos en casa | ~ Exige validar la región y los contratos | La SBS admite nube con requisitos |
| **Tiempo de recuperación** | ✗ Horas o días | ✓ Minutos, automático | Demostrado: 14 s en la prueba de caos |
| **Sostenibilidad** | ✗ PUE 1,6 | ✓ PUE ~1,1 | Menor consumo por unidad de cómputo |

---

## 11. Conclusión

Para CAJA MUNICIPAL ICA la nube es la opción correcta, y el motivo no es
genérico: **es la inferencia**.

Alojar QAI on-premise obligaría a comprar y operar servidores con GPU que
estarían ociosos la mayor parte del día —el patrón de uso se concentra en dos
franjas de dos horas— y que quedarían obsoletos en tres años. Es exactamente
el tipo de carga para la que el pago por consumo fue concebido.

Los tres problemas del AS-IS se resuelven además por añadidura: el
procesamiento distribuido absorbe los logs de auditoría, las réplicas eliminan
el punto único de falla, y la observabilidad llega de serie.

El único criterio donde on-premise gana es el **control**, y la caja puede
compensarlo parcialmente eligiendo la región, cifrando con sus propias claves
y conservando la portabilidad: todo el despliegue está en contenedores y
Terraform, de modo que llevárselo a otro proveedor es trabajo acotado, no un
rediseño.

---

## 12. Supuestos editables

Para ajustar el ejercicio, estos son los valores que más mueven el resultado:

| Supuesto | Valor usado | Dónde impacta |
|---|---|---|
| Consultas por día hábil | 1 800 | Dimensionado de GPU y costo de Bedrock |
| Tokens por consulta | 2 900 | Costo de Bedrock |
| Precio de un servidor GPU | 42 000 USD | 26 % del CAPEX |
| Tarifa eléctrica | 0,16 USD/kWh | OPEX de energía |
| PUE | 1,6 | Consumo total de la instalación |
| Retención de logs | 5 años | Capacidad de almacenamiento |
| Personal dedicado | 1,5 personas | 43 % del OPEX |
