import numpy as np
sig = lambda z: 1 / (1 + np.exp(-np.clip(z, -30, 30)))

class Learner:
    """Starts from a trusted baseline and learns only the correction."""
    def __init__(self, n, trust=200.0, memory=0.999):
        self.w = np.zeros(n)
        self.prior = np.eye(n) * trust       # higher = needs more proof
        self.P = self.prior.copy()           # evidence so far
        self.memory = memory                 # below 1 = old results fade

    def predict(self, base_p, x):
        return sig(np.log(base_p / (1 - base_p)) + self.w @ x)

    def learn(self, base_p, x, won):         # call only after the result
        p = self.predict(base_p, x)
        self.P = self.memory * self.P + (1 - self.memory) * self.prior
        self.P += p * (1 - p) * np.outer(x, x)
        pull = (1 - self.memory) * self.prior @ self.w
        self.w += np.linalg.solve(self.P, (won - p) * x - pull)
