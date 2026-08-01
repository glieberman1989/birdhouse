import time
import board
import adafruit_ina260

i2c = board.I2C()
ina260 = adafruit_ina260.INA260(i2c)

while True:
    voltage = ina260.voltage
    current_ma = ina260.current
    power_mw = ina260.power

    print(f"Voltage: {voltage:.3f} V")
    print(f"Current: {current_ma:.1f} mA")
    print(f"Power:   {power_mw / 1000:.3f} W")
    print("-" * 30)

    time.sleep(2)
