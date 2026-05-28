from collections import deque
from typing import List
from models import WorkOrder

MAX_STORED = 50


class WorkOrderStore:
    def __init__(self):
        self._orders: deque[WorkOrder] = deque(maxlen=MAX_STORED)

    def add(self, work_order: WorkOrder):
        self._orders.appendleft(work_order)  # newest first

    def all(self) -> List[WorkOrder]:
        return list(self._orders)

    def non_nominal(self) -> List[WorkOrder]:
        return [wo for wo in self._orders if wo.anomaly_type != "nominal"]

    def clear(self):
        self._orders.clear()

    def count(self) -> int:
        return len(self._orders)
