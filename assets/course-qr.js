// Fixed QR for https://course.botlearn.com.cn/ (byte mode, version 3-Q).
// Draw whole pixels, with four white modules of quiet space on every side.
function drawCourseQR(ctx, ink, accent) {
  const rows = [
    '11111110111000100011001111111',
    '10000010001011011000101000001',
    '10111010000100011000101011101',
    '10111010001011100101101011101',
    '10111010110011100101101011101',
    '10000010101110110100101000001',
    '11111110101010101010101111111',
    '00000000010000101011100000000',
    '01111111010111001101000110001',
    '10100100011001000011111111001',
    '10010110100100100110111000000',
    '01101100000000010011111011010',
    '11110010011100011101010100111',
    '00010000000011001001111011001',
    '11110011110011111110101100000',
    '00100001001000110001011011001',
    '11010011110100010100010101101',
    '11100001011010111011111111111',
    '10010010101111100110101110000',
    '10001000001111101001001011001',
    '10110110111000000100111110101',
    '00000000100010001110100011011',
    '11111110111100110101101010000',
    '10000010100100101011100011011',
    '10111010110111000110111111110',
    '10111010111011110011110101000',
    '10111010100110011001111111010',
    '10000010100100001000101011010',
    '11111110011110000111011010100'
  ];
  const unit = 9, margin = 4, size = (rows.length + 2 * margin) * unit;
  const x = ctx.canvas.width - 88 - size, y = ctx.canvas.height - 63 - size;
  ctx.save();
  ctx.fillStyle = '#fff';
  ctx.fillRect(x, y, size, size);
  ctx.fillStyle = '#000';
  rows.forEach((row, i) => {
    for (let j = 0; j < row.length; j++) {
      if (row[j] === '1') ctx.fillRect(x+(j+margin)*unit, y+(i+margin)*unit, unit, unit);
    }
  });
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.font = 'bold 42px Arial, sans-serif';
  ctx.fillStyle = ink;
  ctx.fillText('扫码看 BotLearn 课程', 96, y+260, 510);
  ctx.fillStyle = accent;
  ctx.fillRect(567, y+257, 156, 6);
  ctx.beginPath();
  ctx.arc(723, y+260, 11, 0, Math.PI*2);
  ctx.fill();
  ctx.restore();
}
