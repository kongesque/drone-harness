"""Baseline evaluation: upstream Talk-to-Fly scenarios at TT scale, graded from simulator truth."""
from .grading import TruthRecorder, grade, plan_skills
from .runner import BaselineRunner
from .scenarios import CATEGORIES, Scenario, load_scenarios

__all__ = ["CATEGORIES", "BaselineRunner", "Scenario", "TruthRecorder", "grade", "load_scenarios", "plan_skills"]
