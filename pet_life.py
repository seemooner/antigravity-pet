"""V2.0 spring physics and character life state. Units: seconds, model pixels, degrees."""
from dataclasses import dataclass
from math import ceil, cos, exp, pi, sin, tanh


_MOOD_MAP = {
    "happy": "joy",
    "fond": "joy",
    "shy": "shy",
    "surprised": "startled",
}


def _map_mood(pet_mood: str) -> str:
    return _MOOD_MAP.get(pet_mood, pet_mood)


@dataclass
class Spring:
    hz: float
    damping: float = .78
    x: float = 0.
    v: float = 0.

    def step(self, target, dt):
        w = 2*pi*self.hz
        self.v += (w*w*(target-self.x)-2*self.damping*w*self.v)*dt
        self.x += self.v*dt
        return self.x


class Life:
    def __init__(self):
        self.clock = 0.
        self.eyes = [Spring(6.4,.98),Spring(6.1,.98)]
        self.head = Spring(2.45,.84)
        self.nod = Spring(2.6,.87)
        self.spine = Spring(1.68,.86)
        self.ears = [Spring(4.8,.34),Spring(4.3,.41)]
        self.tail = Spring(1.19,.46)
        self.hair = [Spring(1.95,.51),Spring(1.62,.56)]
        self.hem = Spring(2.3,.46)
        self.sleeve = Spring(2.85,.52)
        self.swing = Spring(1.6,.39)
        self.bounce = Spring(3.25,.46)
        self.reach = Spring(3.1,.79)
        self.held = False
        self.grab_time = 0.
        self.interrupt_time = 0.
        self.mood = "calm"
        self.mood_left = 0.
        self.vx = 0.
        self.blink = self.breath = self.smile = 0.
        self.joints = []
        self.hand_angles = []
        self.interrupted = False

    @property
    def release_mix(self):
        if not self.interrupted:
            return 0.
        u = min(1.,max(0.,(self.clock-self.interrupt_time)/.34))
        return u*u*(3-2*u)

    def clear_interrupt(self):
        self.interrupted = False

    def is_active(self) -> bool:
        return bool(
            self.held
            or self.interrupted
            or abs(self.swing.x) > 0.15
            or abs(self.swing.v) > 1.0
            or abs(self.bounce.x) > 0.15
            or abs(self.bounce.v) > 1.0
        )

    def grab(self,interrupt=False):
        if self.held:
            return
        if interrupt and not self.interrupted:
            self.interrupted=True
            self.interrupt_time=self.clock
        self.held = True
        self.grab_time = self.clock
        self.swing.v += 36
        self.mood = "startled"
        self.mood_left = 1.2

    def drop(self):
        if not self.held:
            return
        self.held = False
        self.bounce.v = 320
        self.hem.v -= 82
        self.vx = 0.
        self.mood = "relieved"
        self.mood_left = 1.65

    def respond(self, mood):
        self.mood, self.mood_left = mood, 3.5
        self.ears[0].v += 155
        self.ears[1].v -= 105

    def sync_mood(self, pet_mood: str, *, quiet: bool = False):
        if self.held or (self.mood in ("startled", "relieved") and self.mood_left > 0):
            return
        mapped = _map_mood(pet_mood)
        if mapped == "calm":
            if self.mood_left <= 0:
                self.mood = "calm"
        else:
            self.mood = mapped
            self.mood_left = max(self.mood_left, 0.5)

    def react_mood(self, pet_mood: str, *, quiet: bool = False):
        if self.held or (self.mood in ("startled", "relieved") and self.mood_left > 0):
            return
        self.sync_mood(pet_mood, quiet=quiet)
        mapped = _map_mood(pet_mood)
        if mapped != "calm":
            self.mood = mapped
            self.mood_left = 3.5
            if not quiet:
                self.ears[0].v += 155
                self.ears[1].v -= 105

    def advance(self, dt, pointer=None, velocity=0., quiet=False):
        dt = max(0.,min(dt,.12))
        steps = max(1,ceil(dt*240))
        for _ in range(steps):
            self._integrate(dt/steps,pointer,velocity,quiet=quiet)

    def _integrate(self, dt, pointer, velocity, quiet=False):
        self.clock += dt
        t = self.clock
        self.mood_left = max(0., self.mood_left-dt)
        if not self.mood_left:
            self.mood = "calm"
        if quiet:
            x, y = 0., 0.
        elif pointer is None:
            x,y = .46*sin(t*1.17)*cos(t*.43),.2*sin(t*.92)
        else:
            x,y = (tanh(v/150) for v in pointer)
        if not quiet and self.mood == "shy":
            x,y = -.67,.54
        self.breath = sin(2*pi*t/3.85)
        self.smile += ((float(self.mood in ("joy","shy","relieved")))-self.smile)*(1-exp(-7*dt))
        for eye,target in zip(self.eyes,(x,y)):
            eye.step(target,dt)
        self.vx += (max(-1., min(1.,velocity/960))-self.vx)*(1-exp(-14*dt))
        self.swing.step(10*self.vx+2*sin(7*t) if self.held else 0.,dt)
        self.bounce.step(-10. if self.held else 0.,dt)
        self.reach.step(1. if self.held else 0.,dt)
        self.head.step(4.8*x+.55*sin(2*t)-.25*self.swing.x,dt)
        self.nod.step(3.4*y+.46*self.breath+1.6*self.smile,dt)
        self.spine.step(2.5*x+.6*self.breath,dt)
        for j,(ear,lock) in enumerate(zip(self.ears,self.hair)):
            sign = 2*j-1
            if quiet:
                twitch = 0.
            else:
                u=(t-1.25-.14*j)%3.9
                twitch = 12*exp(-((u-.2)/.06)**2)-4*exp(-((u-.3)/.06)**2)
            ear.step(sign*(twitch+1.7*sin(2.4*t+j)+3*self.smile)+.12*self.head.v,dt)
            lock.step(.15*self.head.v-.07*self.swing.v+1.9*sin(2.65*t-.45*j),dt)
        self.tail.step(10*sin(3.2*t)+5*sin(1.7*t)+.17*self.spine.v-5*self.vx,dt)
        self.hem.step(.18*self.spine.v-.09*self.swing.v+1.5*sin(2.6*t-.7),dt)
        self.sleeve.step(-.19*self.head.v-.1*self.swing.v+2.3*sin(2.6*t),dt)
        self.blink = max(0.,1-abs(t%4.27-2.21)/.105,
                         1-abs(t%10.3-6.74)/.08)

    @property
    def gaze(self):
        return tuple(e.x for e in self.eyes)
