"""Curated Create input used by the explicit showcase bootstrap job."""

from ai_native.agent.model import Model
from ai_native.runtime.arcade import arcade_entry
from ai_native.runtime.creation import CreationPlan
from ai_native.runtime.showcase import demo_cover, demo_game


class ShowcaseModel(Model):
    @property
    def generation_mode(self) -> str:
        return 'curated'

    def creation_plan(self, prompt, picture, feedback='') -> CreationPlan:
        design, rules = demo_game('gates')
        return CreationPlan(design=design, mode='multi', level_count=len(rules.boards), runtime='arcade',
                            arcade_genre=rules.genre, core_loop='移动和推动方块以同时压住机关板',
                            objective='开启出口并完成四关', failure_rule='推入死角时撤销或重开')

    def generate_from_spec(self, spec, seed, picture, feedback) -> str:
        _, rules = demo_game('gates')
        return arcade_entry(spec.design, rules)

    def poster(self, prompt, design, picture, seed):
        return demo_cover('gates')
