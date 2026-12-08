#include <model/queue.h>

static uint8_t items[MAX_SIZE_QUEUE];
static uint8_t head = 0;
static uint8_t tail = 0;
static uint8_t count = 0;

uint8_t isfull() {
  return count >= MAX_SIZE_QUEUE ? 1 : 0;
}

uint8_t isempty() {
  return count == 0 ? 1 : 0;
}

void push(uint8_t newitem) {
  if (isfull()) {
    return;
  }
  items[tail] = newitem;
  tail = (tail + 1) % MAX_SIZE_QUEUE;
  count++;
}

uint8_t pop() {
  if (isempty()) {
    return 255;
  }
  uint8_t tmp = items[head];
  head = (head + 1) % MAX_SIZE_QUEUE;
  count--;
  return tmp;
}

void queue_clear() {
  head = 0;
  tail = 0;
  count = 0;
}
