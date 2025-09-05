"""Consumidor de evento (Azure Bus Service)"""

import os
import json
import time
from dotenv import load_dotenv
from azure.servicebus import ServiceBusClient, ServiceBusMessage
from app.models import VarianteProducto
from app.utils.logger import logger
from app.database import SessionLocal

load_dotenv()


SERVICE_BUS_CONNECTION = os.getenv("AZURE_SERVICE_BUS_CONNECTION")
TOPIC_NAME = os.getenv("TOPIC_NAME_CONSUMER")
SUBSCRIPTION_NAME = os.getenv("SUBSCRIPTION_NAME_CONSUMER")
PAID = "approved"


def process_order_paid_event(order_paid: dict):
    """
    Procesa un evento de orden pagada:
    - Verifica que el estado sea 'approved'.
    - Para cada ítem, busca la variante correspondiente y reduce el stock según la cantidad.
    """

    order_id = order_paid.get("order_id")
    items = order_paid.get("items", [])
    status = order_paid.get("status")

    if status != PAID:
        logger.warning("Orden 🆔 %s no está aprobada. Estado: %s", order_id, status)
        return

    with SessionLocal() as db:
        try:
            for item in items:
                producto_id = item.get("producto_id")
                variante_id = item.get("variante_id")
                quantity = item.get("quantity", 1)

                variante = (
                    db.query(VarianteProducto)
                    .filter(
                        VarianteProducto.id == variante_id,
                        VarianteProducto.producto_id == producto_id,
                    )
                    .first()
                )

                if not variante:
                    logger.error(
                        "Variante no encontrada: producto %s, variante %s",
                        producto_id,
                        variante_id,
                    )
                    continue

                old_stock = variante.stock_variante_producto
                variante.stock_variante_producto -= quantity
                logger.info(
                    "Stock actualizado para variante %s: %d → %d",
                    variante_id,
                    old_stock,
                    variante.stock_variante_producto,
                )

            db.commit()
            logger.info(
                "Todos los items procesados y stock actualizado para orden %s", order_id
            )

        except Exception as e:  # pylint: disable=broad-exception-caught
            db.rollback()
            logger.exception("Fallo al procesar orden %s: %s", order_id, e)


def handle_message(message: ServiceBusMessage):
    """
    Procesa un mensaje recibido desde Azure Service Bus que contiene un evento de pago.
    Maneja errores de forma controlada para evitar que un fallo interrumpa el procesamiento.
    """

    try:
        # Concatenar y decodificar el cuerpo del mensaje
        body_bytes = b"".join(message.body)
        body = json.loads(body_bytes.decode("utf-8"))

        process_order_paid_event(body)

    except json.JSONDecodeError as e:
        logger.error("Error decodificando JSON del mensaje %s : ", {e})

    except (TypeError, KeyError, AttributeError, ValueError) as e:
        logger.warning("Error procesando datos del evento de pago %s : ", {e})

    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.exception("Error inesperado al manejar el mensaje %s : ", {e})


def consume_events():
    """
    Escucha y procesa mensajes del topic de pagos en Azure Service Bus.
    """

    with ServiceBusClient.from_connection_string(SERVICE_BUS_CONNECTION) as client:
        receiver = client.get_subscription_receiver(
            topic_name=TOPIC_NAME, subscription_name=SUBSCRIPTION_NAME
        )

        with receiver:
            logger.info("[🔄] Product Service esperando eventos de order...")

            while True:
                try:
                    messages = receiver.receive_messages(
                        max_message_count=10,
                        max_wait_time=5,  # espera máxima para recibir mensajes
                    )

                    for msg in messages:
                        try:
                            handle_message(msg)
                            receiver.complete_message(msg)
                        except Exception as e:  # pylint: disable=broad-exception-caught
                            logger.exception(
                                "Error procesando mensaje individual %s : ", {e}
                            )

                    time.sleep(1)  # Evita consumo excesivo de CPU

                except KeyboardInterrupt:
                    logger.info("Escucha detenida manualmente.")
                    break
                except Exception as e:  # pylint: disable=broad-exception-caught
                    logger.exception("Error al recibir mensajes del bus %s : ", {e})
                    time.sleep(5)  # Espera antes de reintentar


if __name__ == "__main__":
    consume_events()
