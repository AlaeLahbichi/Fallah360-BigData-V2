"""Une seule session Spark pour tous les tests : celle du projet (avec Delta). Une session « nue » créée par un
fichier de test serait réutilisée par les suivants (même JVM) et ne saurait pas lire Delta."""
from __future__ import annotations

import os
import sys

import pytest


@pytest.fixture(scope="session")
def spark():
    os.environ["PYSPARK_PYTHON"] = os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable
    from src.spark.session import session
    s = session("tests")
    s.conf.set("spark.sql.session.timeZone", "UTC")
    yield s
