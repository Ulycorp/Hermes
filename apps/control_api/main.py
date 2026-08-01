"""Control API — service de supervision (PLAN sections 18 et 116-119).

Les onze endpoints de lecture et les six actions de PLAN sections 116-117
sont montes ici. Le conteneur de dependances (`ControlContext`) est injecte
dans `app.state.control` : sans lui, toutes les routes repondent `503`
plutot que de renvoyer des donnees vides qui passeraient pour un systeme
sain.

Rappel de la contrainte de MASTER section 49 : « le dashboard n'est pas
requis pour faire fonctionner le moteur autonome ». Ce service peut tomber
sans arreter le trading — et il ne peut rien faire que les autres composants
n'autorisent deja.
"""

from fastapi import FastAPI

from apps.common import build_service_app
from apps.control_api.context import ControlContext
from apps.control_api.routes import router
from infrastructure.config import Settings


def create_app(
    settings: Settings | None = None, *, context: ControlContext | None = None
) -> FastAPI:
    """Fabrique l'application. Les tests injectent configuration et conteneur."""
    app = build_service_app(
        settings,
        default_service_name="control-api",
        title="hermes-forex control-api",
        summary="Supervision du systeme de trading Forex autonome (demo)",
        routers=(router,),
    )
    if context is not None:
        app.state.control = context
    return app


app = create_app()
