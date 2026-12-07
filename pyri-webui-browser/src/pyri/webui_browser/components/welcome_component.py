from typing import List, Dict, Callable, Any
import importlib.resources
from RobotRaconteur.Client import *
from ..pyri_vue import PyriVue, VueComponent, vue_register_component


@VueComponent
class PyriWelcomePanel(PyriVue):
    vue_template = importlib.resources.files(__package__).joinpath("welcome_component.html").read_text(encoding="utf-8")

    def __init__(self):
        super().__init__()


def register_vue_components():
    vue_register_component("pyri-welcome", PyriWelcomePanel)
