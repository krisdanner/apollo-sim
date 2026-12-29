  if (State == &trainer)
    {
      if (Channel == 014 && (Value & 010))
        drive = State->Erasable[0][055] & 077777;
      return;
    }
  // Optional LM peripheral for apollo_sim.py. Luminary writes a signed
  // pulse count to THRUST before enabling the drive on channel 14, bit 4.
  // Transfer the burst at once; the peripheral models the actuator slew.
  if (Channel == 014 && (Value & 010) && getenv ("APOLLO_SIM_DPS"))
    {
      int pulses = State->Erasable[0][055] & 077777;
      State->Erasable[0][055] = 0;
      State->InputChannel[014] &= ~010;
      Value &= ~010;
      if (pulses != 0 && pulses != 077777)
        ChannelOutput (State, 0164, pulses);
    }
