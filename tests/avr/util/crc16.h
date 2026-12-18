uint16_t _crc_xmodem_update(uint16_t crc,uint8_t data){
  crc ^= data << 8;
  for(int i=0;i<8;i++) crc=(crc<<1)^((crc&0x8000)?0x1021:0);
  return crc;
}
